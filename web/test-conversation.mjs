import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'

const live = process.argv.includes('--live')
const interrupt = process.argv.includes('--interrupt')
assert.ok(!(live && interrupt), 'Use rehearsal for interruption replay')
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
  if (interrupt) await page.addInitScript(() => {
    window.links = []
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        super(...args)
        if (new URL(this.url).port === '7880') window.links.push(this)
      }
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
      window.clip = source.buffer
      source.connect(mic)
      source.start(input.currentTime + 0.45)
      window.utteranceEnd = performance.now() + 450 + source.buffer.duration * 1000
    }, wav.toString('base64'))
    if (interrupt) {
      await page.waitForFunction(() => document.querySelector('audio')?.srcObject?.active)
      const signal = await page.evaluate(async () => {
        const analyser = input.createAnalyser()
        analyser.fftSize = 1024
        const remote = input.createMediaStreamSource(document.querySelector('audio').srcObject)
        remote.connect(analyser)
        const samples = new Float32Array(analyser.fftSize)
        let first, onset, last, late = 0, after = 0
        const deadline = input.currentTime + 20
        while (input.currentTime < deadline) {
          analyser.getFloatTimeDomainData(samples)
          const t = input.currentTime
          if (samples.some(v => Math.abs(v) > 0.01)) {
            first ??= t
            if (!onset && t - first > 0.35) {
              const barge = input.createBufferSource()
              barge.buffer = clip
              barge.connect(mic)
              onset = t + 0.05
              barge.start(onset)
            }
            if (onset && t >= onset) {
              if (t < onset + 2) last = t - onset
              else if (t < onset + clip.duration) late++
              else after++
            }
          }
          if (after >= 6) break
          await new Promise(resolve => setTimeout(resolve, 15))
        }
        remote.disconnect()
        return { stopMs: last == null ? null : Math.round(last * 1000), late, after }
      })
      console.log('Synthetic overlap, remote signal proxy', signal)
      assert.ok(signal.stopMs != null && signal.stopMs < 1800)
      assert.equal(signal.late, 0, 'Old reply returned while caller was speaking')
      assert.ok(signal.after >= 6, 'No second reply')
      await page.getByText('Call ended', {exact:true}).waitFor()
      await button('Transcript').click()
      const lines = await page.locator('dialog .captions p').allTextContents()
      console.log('Rehearsal transcript', lines)
      assert.equal(lines.length, 4)
      assert.match(lines[1], /interrupted/)
      assert.doesNotMatch(lines[1], /voice check/)
      assert.match(lines[3], /voice check/)
      await button('Close').click()
      await button('Call again').click()
      await page.getByRole('heading', {name:'Listening'}).waitFor()
      const connections = await page.evaluate(() => {
        const link = links.at(-1)
        if (!link || link.readyState !== WebSocket.OPEN) return 0
        link.close(4000, 'Test signalling loss')
        return links.length
      })
      assert.ok(connections > 0)
      await page.waitForFunction(count => links.length > count &&
        links.at(-1).readyState === WebSocket.OPEN, connections)
      await page.getByText('Reconnecting…').waitFor({state:'hidden'})
      await page.waitForTimeout(1800)
      assert.ok(await page.evaluate(() => mic.stream.active &&
        document.querySelector('audio')?.srcObject?.active))
      assert.equal(await page.locator('main .captions p').count(), 0)
      await button('End call').click()
      assert.deepEqual(errors, [])
      console.log('PASS interruption, partial history silent redial and signalling reconnect')
    } else {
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
      assert.match(timing,/Joined to hangup\s*\d+\.\d s/)
      if (!live) assert.match(timing,/Audio began during text generation/)
      await button('Close').click()
      await page.setViewportSize({width:390,height:844})
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      await button('Transcript').click()
      assert.equal(await page.locator('dialog .captions p').count(),2)
      if (!live) assert.match(await page.locator('dialog').innerText(), /CBC and HbA1c/)
      assert.deepEqual(errors, [])
      console.log('PASS',expected)
    }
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
