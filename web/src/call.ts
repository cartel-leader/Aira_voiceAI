import { Room, RoomEvent, Track, createLocalAudioTrack, type LocalAudioTrack } from 'livekit-client'

export type CallState = {
  phase: 'idle' | 'connecting' | 'waiting' | 'reply' | 'done' | 'ended'
  mic: boolean
  blocked: boolean
  message: string
  caption: string
  joinedMs?: number
  playingMs?: number
}

export const idle: CallState = { phase: 'idle', mic: false, blocked: false, caption: '', message: '' }

export function startCall(update: (patch: Partial<CallState>) => void) {
  const start = performance.now()
  const room = new Room()
  const audio = document.createElement('audio')
  audio.autoplay = true
  const controller = new AbortController()
  let mic: LocalAudioTrack | undefined
  let stopped = false
  let deadline = window.setTimeout(() => end('Connection timed out. Check the local services and try again.'), 30000)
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
    update({ phase: 'ended', mic: false, blocked: false, message })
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

  room.on(RoomEvent.Disconnected, () => end('Disconnected. Start another call to retry.'))
  room.on(RoomEvent.ParticipantDisconnected, () => end('Aira left the call.'))
  room.on(RoomEvent.DataReceived, (bytes, participant, _, topic) => {
    if (stopped || !participant?.isAgent) return
    if (topic === 'aira.greeting') update({ caption: new TextDecoder().decode(bytes) })
    if (topic === 'aira.done') update({ phase: 'done' })
  })
  room.on(RoomEvent.TrackSubscribed, (track, _, participant) => {
    if (stopped || track.kind !== Track.Kind.Audio || !participant.isAgent) return
    audio.addEventListener('playing', () => {
      if (stopped) return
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
      mic = await createLocalAudioTrack()
      if (stopped) return mic.stop()
      update({ mic: true, phase: 'connecting' })
      const response = await fetch('/api/token', {
        method: 'POST', headers: { 'X-Aira-Call': 'start' }, signal: controller.signal,
      })
      if (!response.ok) throw Error()
      const { url, token } = await response.json()
      if (stopped) return
      await room.connect(url, token)
      if (stopped) return room.disconnect()
      update({ joinedMs: elapsed(), phase: 'waiting' })
      await room.localParticipant.publishTrack(mic, { source: Track.Source.Microphone })
    } catch {
      end(mic ? 'Could not connect. Check the Aira services and retry.' :
        'Microphone unavailable. Allow access in your browser and try again.')
    }
  }
  void connect()
  return { end, play }
}
