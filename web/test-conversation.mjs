import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'

const live = process.argv.includes('--live')
const expected = live ? 'live' : 'rehearsal'
const base = 'http://127.0.0.1:8000'
const config = await (await fetch(base + '/api/status')).json()
assert.equal(config.mode, 'local')
assert.equal(config.pipeline, expected, 'Use the matching local launcher')
const wav = await readFile('../.local/caller.wav')
const browser = await chromium.launch({ channel: 'chrome', headless: true,
  args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })

try {
  const page = await browser.newPage({ reducedMotion: 'reduce', viewport: { width: 1100, height: 860 } })
  page.setDefaultTimeout(30000)
  const errors = []
  page.on('pageerror', e => errors.push(e.name))
  // Feed a single known utterance only after the worker is listening.
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      window.input = new AudioContext()
      await input.resume()
      window.mic = input.createMediaStreamDestination()
      return mic.stream
    }
  })
  await page.goto(base)
  const button = name => page.getByRole('button', {name, exact: true})
  await button('Start call').click()
  try {
    await page.getByRole('heading', {name:'Listening'}).waitFor()
    await page.evaluate(async data => {
      const source = input.createBufferSource()
      source.buffer = await input.decodeAudioData(Uint8Array.from(atob(data), c=>c.charCodeAt(0)).buffer)
      source.connect(mic)
      source.start(input.currentTime + 0.45)
      window.utteranceEnd = performance.now() + 450 + source.buffer.duration * 1000
    }, wav.toString('base64'))
    const stats = await page.evaluate(async waitMs => {
      const started = performance.now()
      const analyser = input.createAnalyser()
      const samples = new Float32Array(analyser.fftSize)
      let attached = false, first = null, frames = 0
      while (performance.now() - started < waitMs) {
        const el = document.querySelector('audio')
        if (!attached && el?.srcObject?.active) {
          window.received = input.createMediaStreamSource(el.srcObject)
          received.connect(analyser)
          attached = true
        }
        if (!document.querySelector('audio') && attached) break
        if (el && !el.muted && !el.paused && attached) {
          analyser.getFloatTimeDomainData(samples)
          if (samples.some(v => Math.abs(v) > .01)) {
            first ??= Math.round(performance.now() - utteranceEnd)
            frames++
          }
        }
        if (frames >= 5 && document.querySelector('h1')?.innerText === 'Listening') break
        await new Promise(resolve => setTimeout(resolve, 25))
      }
      return { receivedAfterSpeechMs: first, activeWindows: frames }
    }, live ? 45000 : 23000)
    console.log('Browser signal proxy', stats)
    const lines = await page.locator('main .captions p').allTextContents()
    console.log('Test name matches in synthetic captions', lines.map(line => ({
      cbc: /CBC|सीबीसी/i.test(line), hba1c: /HbA1c|एचबीएवनसी/i.test(line)
    })))
    assert.ok(stats.activeWindows >= 5, 'No sustained reply audio')
    await page.locator('main .captions p').nth(1).waitFor()
    if (!live && process.env.PREVIEW) await page.screenshot({path:'../.local/rehearsal.png'})
    await button('End call').click()
    assert.ok(await page.evaluate(() => mic.stream.getTracks().every(t => t.readyState === 'ended')))
    await button('Timing').click()
    const timing = await page.locator('dialog').innerText()
    console.log(timing)
    assert.match(timing,/Turn 1/)
    if (!live) assert.match(timing,/Audio began during text generation/)
    await button('Close').click()
    await page.setViewportSize({width:390,height:844})
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await button('Transcript').click()
    assert.equal(await page.locator('dialog .captions p').count(),2)
    if (!live) assert.match(await page.locator('dialog').innerText(), /CBC and HbA1c/)
    assert.deepEqual(errors, [])
    console.log('PASS',expected)
  } catch (err) {
    console.error(await page.locator('main .intro').innerText(), errors)
    if (!await page.locator('dialog').isVisible()) {
      await button('Timing').click({timeout: 1500}).catch(() => {})
      console.error(await page.locator('dialog .details').innerText({timeout:1500}).catch(() => 'No metrics'))
    }
    throw err
  }
} finally {
  await browser.close()
}
