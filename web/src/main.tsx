import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, AudioLines, CircleHelp, FileText, Mic, MicOff, Phone, PhoneOff, ShieldCheck, Timer, Volume2, X } from 'lucide-react'
import '@fontsource-variable/manrope'
import { idle, startCall } from './call'
import { Orb } from './orb'
import { Captions, Details } from './Conversation'
import type { Pipeline } from './events'
import './style.css'

const titles = { idle: 'Talk to Aira', connecting: 'Connecting…', waiting: 'Connected', reply: 'Aira is speaking', done: 'Greeting complete', ended: 'Call ended' }
const panels = { help: 'About this call', transcript: 'Transcript', timing: 'Call timing' }

function App() {
  const [pipeline, setPipeline] = useState<Pipeline>('check')
  const [lab, setLab] = useState(false)
  const [gemini, setGemini] = useState(false)
  const [mode, setMode] = useState('')
  const [state, setState] = useState(idle)
  const [panel, setPanel] = useState<keyof typeof panels>('help')
  const dialog = useRef<HTMLDialogElement>(null)
  const session = useRef<ReturnType<typeof startCall> | null>(null)
  const { phase, mic, blocked, message, caption } = state
  const active = phase !== 'idle' && phase !== 'ended'
  const chat = pipeline !== 'check'
  const hosted = mode === 'hosted'
  const live = pipeline === 'live'
  const { conversation } = state
  const speaking = active && (conversation.status === 'speaking' || phase === 'reply')
  const stage = speaking ? 'Aira is speaking' : conversation.status === 'thinking' ? 'Thinking…' :
    conversation.status === 'listening' ? 'Listening' : 'Joining…'
  const description = conversation.missed && conversation.status === 'listening' ? 'I missed that. Please repeat your question.' :
    hosted ? 'LiveKit Cloud and Sarvam process your audio. Use fictional details only.' :
    lab ? 'Fictional bookings only. Say confirm after the full read-back.' :
    live ? 'Speak in Hindi, English or Hinglish. Use fictional details only.' :
    'Speak a sentence to trigger a sample transcript and reply.'
  useEffect(() => {
    fetch('/api/status').then(r => r.json()).then(s => { setLab(s.lab === true); setGemini(s.llm === 'gemini'); setMode(s.mode); setPipeline(s.pipeline) }).catch(() => setMode('offline'))
    const stop = () => session.current?.end()
    window.addEventListener('pagehide', stop)
    return () => { stop(); window.removeEventListener('pagehide', stop) }
  }, [])

  function call() {
    setState({ ...idle, phase: 'connecting' })
    session.current = startCall(pipeline, patch => setState(s => ({ ...s, ...patch })), lab, hosted)
  }

  function show(key: keyof typeof panels) {
    setPanel(key)
    dialog.current?.showModal()
  }

  return <>
    <header>
      <div className="brand"><AudioLines size={31} strokeWidth={2.6}/>Aira</div>
      <div className="tools">
        <span className="badge"><i/>{hosted ? 'Cloud demo' : chat ? lab ? 'Demo lab' : live ? 'Live providers' : 'Rehearsal · ₹0' : mode === 'local' ? 'Local demo' : mode === 'cloud' ? 'Cloud demo' : mode || 'Starting'}</span>
        <button className="icon" aria-label="About this call" onClick={() => show('help')}><CircleHelp/></button>
      </div>
    </header>
    <main className={chat ? 'chat' : ''}>
      <Orb active={speaking}/>
      <div className="eyebrow">AI lab receptionist</div>
      <h1 aria-live="polite">{blocked ? 'Enable sound' : chat && active && mic ? stage : titles[phase]}</h1>
      <p className="intro" role="status">{message || (blocked ? 'Allow audio to hear the greeting.' :
        chat ? description : active ? (!mic ? 'Allow microphone access to connect.' : phase === 'done' ? 'You can end the call or view the transcript.' : 'Voice check only. Use fictional details.') :
        'Test your mic and hear a sample greeting.')}</p>
      {chat && <div className="notice">{live ? `${gemini ? 'Sarvam + Gemini' : 'Sarvam 105B'} · Metered · ${lab ? '6 replies or 100 seconds' : '2 replies or 45 seconds'}` : 'Simulated conversation · Real speech detection'}</div>}
      {chat && (active || conversation.usage) && <Captions data={conversation} compact/>}
      <div className="controls">
        {blocked && <button className="primary" onClick={() => session.current?.play()}><Volume2/>Play</button>}
        {active ? <button className="primary end" onClick={() => session.current?.end()}><PhoneOff/>End call</button> :
          <button className="primary" disabled={!mode || mode === 'offline' || (live && !!state.joinedMs)} onClick={call}><Phone/> {live && state.joinedMs ? 'Live call used' : phase === 'ended' ? 'Call again' : 'Start call'}</button>}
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
          {chat ? <>
            <p>{live ? `Sarvam receives microphone audio and reply text. ${gemini ? 'Gemini' : 'Sarvam'} receives the transcript. Provider policies apply and usage may cost money.` : 'Silero detects speech on your Mac. Your words are not recognized. Both captions and the reply use fixed examples.'}</p>
            <p>Aira is an AI demo for a fictional lab. Use fictional details only. {hosted ? 'Bookings expire when this call ends. No real visits or medical advice.' : lab ? 'Demo changes persist on this Mac. No real visits, calls or medical advice. To check a booking, give its demo reference and the simulation code 2468.' : 'No bookings or medical advice.'}</p>
          </> : <><p>Aira is an AI receptionist for a fictional diagnostic lab. This voice check plays one prepared greeting after the worker receives microphone audio.</p>
          <p>{mode === 'local' ? 'Audio stays on this Mac.' : 'LiveKit Cloud relays your audio.'} Recording is off. Use fictional details only. Conversation and bookings are unavailable.</p></>}
        </>}
        {panel === 'transcript' && chat && <><h3>{live ? 'Current call' : 'Sample conversation'}</h3><Captions data={conversation}/></>}
        {panel === 'transcript' && !chat && (caption ? <><h3><AudioLines/> Aira</h3><p>{caption}</p><small>Prepared greeting · Caller speech is not transcribed</small></> : <p>Aira’s greeting will appear here during the call.</p>)}
        {panel === 'timing' && <>
          {chat && <Details data={conversation} live={live} connectedMs={state.connectedMs}/>}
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
