// App — Skylla Steuerpult im Pallas-HUD-Stil
// Kopf: Titel, Status, Not-Stopp · Links: Kamera · Rechts: Modus + Gelenke

import { useCallback, useState } from 'react'
import ArgosPanel from './components/ArgosPanel'
import CameraView from './components/CameraView'
import EStopButton from './components/EStopButton'
import Library from './components/Library'
import JointPanel from './components/JointPanel'
import LoginPage from './components/LoginPage'
import ModeBar from './components/ModeBar'
import StatusBar from './components/StatusBar'
import ThemeSelector from './components/ThemeSelector'
import VoiceBar from './components/VoiceBar'
import { useSkylla } from './hooks/useSkylla'
import type { Status } from './hooks/useSkylla'

export default function App() {
  const { status, online, message, send, auth, authEnabled, logout, loggedIn } = useSkylla()
  const stop = useCallback(() => send('/api/estop'), [send])
  const [library, setLibrary] = useState(false)

  if (auth === 'pruefen') {
    return <div className="min-h-screen flex items-center justify-center text-glow">…</div>
  }
  if (auth === 'login') {
    return <LoginPage onSuccess={loggedIn} onEstop={() => { fetch('/api/estop', { method: 'POST' }) }} />
  }

  return (
    <div className="lg:h-screen min-h-screen lg:overflow-hidden hud-grid-bg p-3 flex flex-col gap-3">
      <header className="flex flex-wrap items-center gap-3 shrink-0">
        <div className="flex items-center gap-2 mr-2">
          <img src="/skylla.svg" alt="" className="w-7 h-7" />
          <h1 className="eos-title hud-title text-lg text-glow">Skylla</h1>
        </div>
        <div className="flex-1 min-w-0">
          <StatusBar status={status} online={online} />
        </div>
        <div className="flex items-center gap-2">
          <button className="hud-btn-sm" onClick={() => setLibrary(true)} title="Argos library: photos per object">Library</button>
          <ThemeSelector />
          {authEnabled && (
            <button className="hud-btn-sm" onClick={logout} title="Log out">Log out</button>
          )}
          <EStopButton estop={status?.estop ?? false} onStop={stop}
                       onReset={() => send('/api/estop/reset')} />
        </div>
      </header>

      {(message || status?.error) && (
        <div className="hud-card px-3 py-1.5 text-xs shrink-0 truncate" style={{ color: 'var(--color-warning)' }}
             title={message || status?.error}>
          {message || status?.error}
        </div>
      )}

      {library && <Library onClose={() => setLibrary(false)} />}

      <main className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_380px] flex-1 min-h-0 animate-fade-in">
        <CameraView status={status} onCamera={(i) => send('/api/camera', { index: i })} />
        <div className="flex flex-col gap-3 min-h-0">
          <VoiceBar status={status} />
          <ModeBar status={status} onMode={(m) => send('/api/mode', { mode: m })}
                   onSaveRest={() => send('/api/rest/save')}
                   onHand={(hand) => send('/api/hand', { hand })} />
          <SidePanels status={status} send={send} />
        </div>
      </main>
    </div>
  )
}

// Rechte Spalte unten: Argos und Gelenke als Reiter, damit die Seite nicht scrollt.
// Der gewählte Reiter bleibt gespeichert.
function SidePanels({ status, send }: { status: Status | null; send: ReturnType<typeof useSkylla>['send'] }) {
  const [tab, setTab] = useState<'argos' | 'joints'>(() => {
    try { return localStorage.getItem('skylla-tab') === 'joints' ? 'joints' : 'argos' } catch { return 'argos' }
  })
  const choose = (t: 'argos' | 'joints') => {
    setTab(t)
    try { localStorage.setItem('skylla-tab', t) } catch { /* egal */ }
  }
  return (
    <div className="flex flex-col gap-2 flex-1 min-h-0">
      <div className="flex gap-1 shrink-0">
        <button className={`hud-btn-sm flex-1 ${tab === 'argos' ? 'hud-btn-primary' : ''}`} onClick={() => choose('argos')}>Argos</button>
        <button className={`hud-btn-sm flex-1 ${tab === 'joints' ? 'hud-btn-primary' : ''}`} onClick={() => choose('joints')}>Joints</button>
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto">
        {tab === 'argos'
          ? <ArgosPanel status={status} onTarget={(label) => send('/api/target', { label })} />
          : <JointPanel status={status} onJoint={(key, value) => send('/api/joint', { key, value })}
                        onLimit={(key, side) => send('/api/limit', { key, side })} />}
      </div>
    </div>
  )
}
