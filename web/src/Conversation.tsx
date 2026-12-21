import type { Conversation, Turn } from './events'

export function Captions({ data, compact = false }: { data: Conversation; compact?: boolean }) {
  const entries = Object.entries(data.turns)
  return <div className={compact ? 'captions compact' : 'captions'} aria-live="polite">
    {entries.slice(compact ? -1 : 0).map(([n, t]) => <div key={n}>
      {t.user && <p><strong>You</strong>{t.user}</p>}
      {t.assistant && <p><strong>Aira</strong>{t.assistant}{t.interrupted && <small> (interrupted)</small>}</p>}
    </div>)}
    {data.draft && <p><strong>You</strong>{data.draft}</p>}
    {!entries.length && !data.draft && <small>Captions will appear here when you speak.</small>}
  </div>
}

const labels = {
  transcription: 'Transcript ready', endpoint: 'Turn confirmed',
  token: 'First model token', tts: 'First synthesis frame', response: 'End of speech to reply'
} as const

function TurnMetrics({ turn }: { turn: Turn }) {
  return <>
    {(Object.keys(labels) as Array<keyof typeof labels>).map(k => turn[k] != null &&
      <p className="row" key={k}>{labels[k]}<strong>{turn[k]} ms</strong></p>)}
    {turn.overlap != null && <small>{turn.overlap ? 'Audio began during text generation.' : 'Text generation finished before audio began.'}</small>}
  </>
}

export function Details({ data, live, connectedMs }: { data: Conversation; live: boolean; connectedMs?: number }) {
  const u = data.usage
  return <div className="details">
    <h3>{live ? 'Estimated usage' : 'Rehearsal · ₹0'}</h3>
    {u && <>
      <p className="row">Speech input <strong>{u.seconds.toFixed(1)} s</strong></p>
      <p className="row">Speech output <strong>{u.chars} characters</strong></p>
      <p className="row">Model tokens (in / out)<strong>{u.input} / {u.output}</strong></p>
      {connectedMs != null && connectedMs > 0 && <>
        <p className="row">Joined to hangup<strong>{(connectedMs / 1000).toFixed(1)} s</strong></p>
        {live && <p className="row">Speech / connected min<strong>₹{(u.speechInr * 60000 / connectedMs).toFixed(3)}</strong></p>}
      </>}
      {live && <><p className="row">Speech estimate <strong>₹{u.speechInr.toFixed(3)}</strong></p>
        <small>Speech rates from 20 Dec 2026. Excludes credits, taxes, text generation and hosting. LiveKit runs locally. Usage reports may lag.</small></>}
    </>}
    {Object.entries(data.turns).map(([n, t]) => <section key={n}>
      <h3>Turn {n}</h3><TurnMetrics turn={t}/>
    </section>)}
    <small>Worker timings use separate start points. Reply time ends at worker output, before speaker playback.</small>
  </div>
}
