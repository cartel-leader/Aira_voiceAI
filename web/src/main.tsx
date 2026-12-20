import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, AudioLines, CircleHelp, FileText, Mic, MicOff, Phone, PhoneOff, ShieldCheck, Timer, Volume2, X } from 'lucide-react'
import '@fontsource-variable/manrope'
import { idle, startCall } from './call'
import { Orb } from './orb'
import './style.css'

const titles = { idle: 'Talk to Aira', connecting: 'Connecting…', waiting: 'Connected', reply: 'Aira is speaking', done: 'Greeting complete', ended: 'Call ended' }
const panels = { help: 'About this call', transcript: 'Transcript', timing: 'Call timing' }

function App() {
  const [mode, setMode] = useState('')
  const [state, setState] = useState(idle)
  const [panel, setPanel] = useState<keyof typeof panels>('help')
  const dialog = useRef<HTMLDialogElement>(null)
  const session = useRef<ReturnType<typeof startCall> | null>(null)
  const { phase, mic, blocked, message, caption } = state
  const active = phase !== 'idle' && phase !== 'ended'
  useEffect(() => {
    fetch('/api/status').then(r => r.json()).then(s => setMode(s.mode)).catch(() => setMode('offline'))
    const stop = () => session.current?.end()
    window.addEventListener('pagehide', stop)
    return () => { stop(); window.removeEventListener('pagehide', stop) }
  }, [])

  function call() {
    setState({ ...idle, phase: 'connecting' })
    session.current = startCall(patch => setState(s => ({ ...s, ...patch })))
  }

  function show(key: keyof typeof panels) {
    setPanel(key)
    dialog.current?.showModal()
  }

  return <>
    <header>
      <div className="brand"><AudioLines size={31} strokeWidth={2.6}/>Aira</div>
      <div className="tools">
        <span className="badge"><i/>{mode === 'local' ? 'Local demo' : mode === 'cloud' ? 'Cloud demo' : mode || 'Starting'}</span>
        <button className="icon" aria-label="About this call" onClick={() => show('help')}><CircleHelp/></button>
      </div>
    </header>
    <main>
      <Orb active={phase === 'reply'}/>
      <div className="eyebrow">AI lab receptionist</div>
      <h1 aria-live="polite">{blocked ? 'Enable sound' : titles[phase]}</h1>
      <p className="intro" role="status">{message || (blocked ? 'Allow audio to hear the greeting.' :
        active ? (!mic ? 'Allow microphone access to connect.' : phase === 'done' ? 'You can end the call or view the transcript.' : 'Voice check only. Use fictional details.') :
        'Test your mic and hear a sample greeting.')}</p>
      <div className="controls">
        {blocked && <button className="primary" onClick={() => session.current?.play()}><Volume2/>Play</button>}
        {active ? <button className="primary end" onClick={() => session.current?.end()}><PhoneOff/>End call</button> :
          <button className="primary" disabled={!mode || mode === 'offline'} onClick={call}><Phone/> {phase === 'ended' ? 'Call again' : 'Start call'}</button>}
      </div>
      <div className="privacy">{mic ? <Mic/> : <MicOff/>} Mic {mic ? 'on' : 'off'}<b/><ShieldCheck/> Recording off</div>
    </main>
    <footer>
      <button onClick={() => show('transcript')}><FileText/>Transcript</button><span/>
      <button onClick={() => show('timing')}><Timer/>Timing</button>
    </footer>
    <dialog ref={dialog} aria-labelledby="panel" onClick={e => { if (e.target === dialog.current) dialog.current.close() }}>
      <article>
        <div className="row"><h2 id="panel">{panels[panel]}</h2><button className="icon" aria-label="Close" onClick={() => dialog.current?.close()}><X/></button></div>
        {panel === 'help' && <>
          <p>Aira is an AI receptionist for a fictional diagnostic lab. This voice check plays one prepared greeting after the worker receives microphone audio.</p>
          <p>{mode === 'local' ? 'Audio stays on this Mac.' : 'LiveKit Cloud relays your audio.'} Recording is off. Use fictional details only. Conversation and bookings are unavailable.</p>
        </>}
        {panel === 'transcript' && (caption ? <><h3><AudioLines/> Aira</h3><p>{caption}</p><small>Prepared greeting · Caller speech is not transcribed</small></> : <p>Aira’s greeting will appear here during the call.</p>)}
        {panel === 'timing' && <>
          <h3><Activity/> From Start call</h3>
          <p className="row">Room joined <strong>{state.joinedMs ? state.joinedMs + ' ms' : '—'}</strong></p>
          <p className="row">Browser playing event <strong>{state.playingMs ? state.playingMs + ' ms' : '—'}</strong></p>
          <small>Includes microphone permission time. The playing event may precede audible speech.</small>
        </>}
      </article>
    </dialog>
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)
