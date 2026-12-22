import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'

const base = 'http://127.0.0.1:8000'
assert.equal((await (await fetch(base + '/api/status')).json()).mode, 'local',
  'Browser test only runs against the local stack')
const browser = await chromium.launch({
  channel: 'chrome', headless: true,
  args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream']
})

try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 820 } })
  const errors = []
  page.on('pageerror', e => errors.push(e.name))
  await page.addInitScript(() => {
    window.microphones = []
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
    navigator.mediaDevices.getUserMedia = async constraints => {
      const stream = await original(constraints)
      window.microphones.push(...stream.getAudioTracks())
      return stream
    }
  })
  await page.goto(base)
  const button = name => page.getByRole('button', { name, exact: true })
  await page.getByText('Local demo').waitFor()
  if (process.env.PREVIEW) await page.screenshot({ path: '../.local/preview.png' })
  await button('Start call').click()
  try {
    await page.waitForFunction(() => {
      const el = document.querySelector('audio')
      return el && !el.paused && el.currentTime > .05 && !el.muted && el.srcObject?.active
    }, null, { timeout: 18000 })
  } catch {
    console.error(await page.locator('main').innerText(), errors)
    throw new Error('No playing remote track')
  }
  // Check decoded remote signal energy without storing any PCM or listening to the mic.
  const stats = await page.evaluate(async () => {
    const audio = document.querySelector('audio')
    const context = new AudioContext()
    await context.resume()
    const source = context.createMediaStreamSource(audio.srcObject)
    const analyser = context.createAnalyser()
    source.connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    let voiced = 0
    for (let i = 0; i < 60; i++) {
      await new Promise(resolve => setTimeout(resolve, 100))
      analyser.getFloatTimeDomainData(samples)
      const rms = Math.sqrt(samples.reduce((s,x) => s + x*x, 0) / samples.length)
      if (rms > .002) voiced++
    }
    await context.close()
    return { voiced, windows: 60, playerSeconds: audio.currentTime }
  })
  console.log('Remote track', stats)
  assert.ok(stats.voiced > 15 && stats.playerSeconds >= 5)
  await page.getByText('Greeting complete').waitFor({timeout: 8000})
  await button('Transcript').click()
  await page.getByText(/Namaste! I'm Aira/).waitFor()
  await button('Close').click()
  await button('Timing').click()
  console.log(await page.locator('dialog').innerText())
  await button('Close').click()

  async function end() {
    await button('End call').click()
    await page.getByText('Call ended').waitFor()
    await page.waitForFunction(() => window.microphones.length &&
      window.microphones.every(t => t.readyState === 'ended') && !document.querySelector('audio'))
  }
  await end()
  await page.setViewportSize({width: 390, height: 844})
  if (process.env.PREVIEW) await page.screenshot({ path: '../.local/mobile.png' })
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth))
  await button('Call again').click()
  await page.waitForFunction(() => document.querySelector('audio')?.currentTime > .5)
  await end()
  await page.waitForTimeout(400)
  assert.equal(await page.locator('audio').count(), 0)
  // A rejected token must release the microphone, even before room connection.
  await page.route('**/api/token', route => route.fulfill({ status: 503 }))
  await button('Call again').click()
  await page.getByText(/Could not connect/).waitFor()
  assert.ok(await page.evaluate(() => window.microphones.every(t => t.readyState === 'ended')))
  await page.route('**/api/token', route => route.fulfill({
    status: 429, headers: { 'Retry-After': '12' },
  }))
  await button('Call again').click()
  await page.getByText('Too many calls. Try again in 12 seconds.').waitFor()
  assert.ok(await page.evaluate(() => window.microphones.every(t => t.readyState === 'ended')))
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('Denied', 'NotAllowedError') }
  })
  await button('Call again').click()
  await page.getByText(/Microphone unavailable/).waitFor()
  assert.deepEqual(errors, [])
  console.log('PASS: greeting, caption, timing, hangup, second call, mid-playback cleanup, token failure, rate limit, mic denial')
} finally {
  await browser.close()
}
