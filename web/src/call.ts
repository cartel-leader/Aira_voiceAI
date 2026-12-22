import { Room, RoomEvent, Track, createLocalAudioTrack, type LocalAudioTrack } from 'livekit-client'

import { initial, receive, type Conversation, type Pipeline } from './events'

export type CallState = {
  phase: 'idle' | 'connecting' | 'waiting' | 'reply' | 'done' | 'ended'
  conversation: Conversation
  mic: boolean
  blocked: boolean
  message: string
  caption: string
  joinedMs?: number
  connectedMs?: number
  playingMs?: number
}

export const idle: CallState = { conversation: initial, phase: 'idle', mic: false, blocked: false, caption: '', message: '' }

export function startCall(pipeline: Pipeline, update: (patch: Partial<CallState>) => void, lab = false, hosted = false) {
  const start = performance.now()
  const room = new Room()
  const audio = document.createElement('audio')
  audio.autoplay = true
  const controller = new AbortController()
  let mic: LocalAudioTrack | undefined
  let stopped = false
  let joinedAt: number | undefined
  let conversation = initial
  const retry = 'Ask the host for a new invitation.'
  const timeout = hosted ? retry : 'Check the local services and try again.'
  let deadline = window.setTimeout(() => end('Connection timed out. ' + timeout), hosted ? 60000 : 30000)
  const elapsed = () => Math.round(performance.now() - start)

  function end(message = '') {
    if (stopped) return
    stopped = true
    controller.abort()
    window.clearTimeout(deadline)
    mic?.stop()
    audio.pause()
    audio.srcObject = null
    audio.remove()
    room.removeAllListeners()
    void room.disconnect()
    update({ phase: 'ended', mic: false, blocked: false, message,
      connectedMs: joinedAt == null ? undefined : Math.round(performance.now() - joinedAt) })
  }

  async function play() {
    try {
      await room.startAudio()
      if (audio.srcObject) await audio.play()
      if (!stopped) update({ blocked: false })
    } catch {
      if (!stopped) update({ blocked: true })
    }
  }

  function reconnecting() {
    if (!stopped) update({ message: 'Reconnecting…' })
  }
  room.on(RoomEvent.SignalReconnecting, reconnecting)
  room.on(RoomEvent.Reconnecting, reconnecting)
  room.on(RoomEvent.Reconnected, () => {
    if (!stopped) {
      update({ message: '' })
      void play()
    }
  })
  room.on(RoomEvent.Disconnected, () => end('Disconnected. Start another call to retry.'))
  room.on(RoomEvent.ParticipantDisconnected, () => end('Aira left the call.'))
  room.on(RoomEvent.DataReceived, (bytes, participant, _, topic) => {
    if (stopped || !participant?.isAgent) return
    if (topic === 'aira.call' && pipeline !== 'check') {
      const event = JSON.parse(new TextDecoder().decode(bytes))
      if (event.kind === 'error' || event.kind === 'timeout') {
        const stages: Record<string, string> = { recognition: 'Transcription', model: 'Text generation', synthesis: 'Voice synthesis' }
        const stage = stages[event.stage] ?? 'The call'
        return end(stage + (event.kind === 'timeout' ? ' timed out.' : ' failed. ' + (hosted ? retry : 'Check the worker terminal.')))
      }
      if (event.kind === 'limit') return end('Session limit reached. Your transcript is available below.')
      if (event.kind === 'ended') return end()
      if (event.kind === 'ready') {
        window.clearTimeout(deadline)
        deadline = window.setTimeout(() => end('Call timed out.'), lab ? 110000 : 80000)
      }
      conversation = receive(conversation, event)
      update({ conversation })
      return
    }
    if (topic === 'aira.greeting') update({ caption: new TextDecoder().decode(bytes) })
    if (topic === 'aira.done') update({ phase: 'done' })
  })
  room.on(RoomEvent.TrackSubscribed, (track, _, participant) => {
    if (stopped || track.kind !== Track.Kind.Audio || !participant.isAgent) return
    audio.addEventListener('playing', () => {
      if (stopped) return
      if (pipeline !== 'check') {
        update({ playingMs: elapsed() })
        return
      }
      window.clearTimeout(deadline)
      deadline = window.setTimeout(() => end('The voice check has ended.'), 60000)
      update({ phase: 'reply', playingMs: elapsed() })
    }, { once: true })
    document.body.append(audio)
    track.attach(audio)
    void play()
  })

  void room.startAudio().catch(() => {})
  async function connect() {
    try {
      mic = await createLocalAudioTrack({ echoCancellation: true, noiseSuppression: true })
      if (stopped) return mic.stop()
      update({ mic: true, phase: 'connecting' })
      const response = await fetch('/api/token', {
        method: 'POST', headers: { 'X-Aira-Call': 'start' }, signal: controller.signal,
      })
      if (response.status === 429) {
        const wait = response.headers.get('Retry-After')
        return end(wait ? `Too many calls. Try again in ${wait} seconds.` :
          hosted ? retry : 'Live session already used. Restart the launcher to allow another.')
      }
      if (!response.ok) throw Error()
      const { url, token } = await response.json()
      if (stopped) return
      await room.connect(url, token)
      if (stopped) return room.disconnect()
      joinedAt = performance.now()
      update({ joinedMs: elapsed(), phase: 'waiting' })
      await room.localParticipant.publishTrack(mic, { source: Track.Source.Microphone })
    } catch {
      end(mic ? hosted ? retry : 'Could not connect. Check the Aira services and retry.' :
        'Microphone unavailable. Allow access in your browser and try again.')
    }
  }
  void connect()
  return { end, play }
}
