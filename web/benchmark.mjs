// Synthetic microphone and received signal use the same AudioContext clock.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'

const url = 'http://127.0.0.1:8000'
const config = await (await fetch(url + '/api/status')).json()
assert.equal(config.mode, 'local')
assert.equal(config.pipeline, 'rehearsal')
assert.equal(config.replay, process.argv[2])
const caller = (await readFile('../.local/caller.wav')).toString('base64')
const ack = (await readFile(process.argv[3])).toString('base64')
const browser = await chromium.launch({ channel: 'chrome', headless: true,
  args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })

async function run(page, kind, offset) {
  page.setDefaultTimeout(20000)
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      window.ctx = new AudioContext()
      await ctx.resume()
      window.mic = ctx.createMediaStreamDestination()
      return mic.stream
    }
  })
  await page.goto(url)
  const button = name => page.getByRole('button', {name, exact:true})
  await button('Start call').click()
  await page.getByRole('heading', {name:'Listening'}).waitFor()
  await page.waitForFunction(() => document.querySelector('audio')?.srcObject?.active)
  const signal = await page.evaluate(async ({caller, ack, kind, offset}) => {
    const decode = text => ctx.decodeAudioData(Uint8Array.from(atob(text), c=>c.charCodeAt(0)).buffer)
    const clip = await decode(caller)
    const probe = kind === 'ack' ? await decode(ack) : clip
    function play(buffer, start) {
      const src = ctx.createBufferSource()
      src.buffer = buffer
      src.connect(mic)
      src.start(start)
    }
    const analyser = ctx.createAnalyser()
    analyser.fftSize = 1024
    ctx.createMediaStreamSource(document.querySelector('audio').srcObject).connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    const lastVoice = clip.getChannelData(0).findLastIndex(x => Math.abs(x) > 0.01)
    const probeStart = probe.getChannelData(0).findIndex(x => Math.abs(x) > 0.01)
    const start = ctx.currentTime + 0.4
    play(clip, start)
    const end = start + (lastVoice + 1) / clip.sampleRate
    let first, onset, last, late = 0, resumed = 0
    while (ctx.currentTime < end + 21) {
      analyser.getFloatTimeDomainData(samples)
      const t = ctx.currentTime
      if (t > end && samples.some(v => Math.abs(v) > 0.01)) {
        first ??= t
        if (!onset && t >= first + offset) {
          onset = t + 0.06 + probeStart / probe.sampleRate
          play(probe, t + 0.06)
        }
        if (onset && t >= onset) {
          if (t < onset + 2) last = t
          else if (t < onset + 3.8) late++
          else resumed++
        }
      }
      // A second 4.3s utterance needs endpointing and a complete 5.7s reply.
      if (onset && t > onset + (kind === 'interrupt' ? 14 : 9)) break
      if (!document.querySelector('audio')) break
      await new Promise(resolve => setTimeout(resolve, 12))
    }
    return {reply_ms: first ? Math.round(1000*(first-end)) : null,
      scheduled: Boolean(onset), stop_ms: kind === 'interrupt' && last ? Math.round(1000*(last-onset)) : null,
      late, resumed, rate_hz: ctx.sampleRate}
  }, {caller, ack, kind, offset})
  const end = button('End call')
  if (await end.isVisible()) await end.click()
  await button('Transcript').click()
  const lines = await page.locator('dialog .captions p').allTextContents()
  const interrupted = lines[1]?.includes('(interrupted)') ?? false
  const complete = lines[1]?.includes('voice check') ?? false
  const answered = lines[3]?.includes('voice check') ?? false
  await button('Close').click()
  await button('Timing').click()
  const details = await page.locator('dialog').innerText()
  const timings = [...details.matchAll(/(Transcript ready|Turn confirmed|First model token|First synthesis frame|End of speech to reply)\s+(\d+) ms/g)]
  return {...signal, interrupted, complete, answered,
    worker: timings.map(m => [m[1], Number(m[2])])}
}

try {
  for (const [kind, offset] of [['interrupt',0.35], ['ack',0.35], ['interrupt',0.65], ['ack',0.65]]) {
    const page = await browser.newPage({reducedMotion:'reduce'})
    const info = {kind, offset, chrome:browser.version()}
    try {
      console.log(JSON.stringify({...info, ...await run(page, kind, offset)}))
    } catch (error) {
      console.log(JSON.stringify({...info, failure:error.name}))
    } finally {
      await page.close()
    }
  }
} finally {
  await browser.close()
}
