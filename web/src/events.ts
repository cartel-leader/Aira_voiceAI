export type Pipeline = 'check' | 'rehearsal' | 'live'
export type Usage = {
  seconds: number
  chars: number
  reportedSeconds: number
  reportedChars: number
  input: number
  output: number
  speechInr: number
}

export type Turn = {
  user?: string
  assistant?: string
  interrupted?: boolean
  endpoint?: number
  transcription?: number
  token?: number
  tts?: number
  response?: number
  overlap?: boolean
}

type SpeechEvent = { turn: number } & (
  | { kind: 'ready' | 'error' | 'limit' | 'ended' | 'timeout' | 'missed' }
  | { kind: 'state', state: string }
  | { kind: 'caption' | 'draft', text: string }
  | { kind: 'token', ms: number }
  | { kind: 'audio', ms: number, overlap: boolean }
  | { kind: 'message', role: 'assistant' | 'user', text: string, interrupted: boolean, timing: Partial<Turn> }
  | ({ kind: 'usage' } & Usage)
)

export type Conversation = {
  turns: Record<number, Turn>
  draft: string
  missed?: boolean
  usage?: Usage
  status: string
}

export const initial: Conversation = { turns: {}, draft: '', status: '' }

export function receive(current: Conversation, event: SpeechEvent): Conversation {
  const next = { ...current }
  const turn = { ...current.turns[event.turn] }
  switch (event.kind) {
    case 'ready': return { ...next, status: 'listening' }
    case 'state': return { ...next, status: event.state }
    case 'usage': return { ...next, usage: event }
    case 'missed': return { ...next, draft: '', missed: current.status === 'listening' }
    case 'draft': return { ...next, draft: event.text, missed: false }
    case 'token': turn.token = event.ms; break
    case 'audio': turn.overlap = event.overlap; turn.tts = event.ms; break
    case 'caption': turn.assistant = (turn.assistant ?? '') + event.text; break
    case 'message':
      Object.assign(turn, event.timing)
      turn[event.role] = event.text
      if (event.role === 'user') {
        next.draft = ''
        next.missed = false
      }
      else turn.interrupted = event.interrupted
      break
    default: return current
  }
  next.turns = { ...next.turns, [event.turn]: turn }
  return next
}
