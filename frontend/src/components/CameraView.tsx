// CameraView — Live-Bild der Handgelenk-Kamera (MJPEG) mit HUD-Rahmen, umschaltbar auf die Kamera von oben
// Unten: erkannte Geste; oben rechts: Kameraauswahl (Nummer wechselt nach dem Ein-/Ausstecken)

import { useState } from 'react'
import type { Status } from '../hooks/useSkylla'

const GESTE: Record<string, string> = { Zeigen: 'Point', Greifen: 'Grip' }

interface Props {
  status: Status | null
  onCamera: (index: number) => void
}

export default function CameraView({ status, onCamera }: Props) {
  const cam = status?.camera
  const overhead = status?.overhead
  const [topView, setTopView] = useState(false)
  const top = topView && !!overhead?.available
  const shown = top ? overhead : cam
  return (
    <div className="hud-card p-3 flex flex-col gap-2 h-full min-h-0">
      <div className="flex items-center justify-between">
        <h2 className="hud-title text-sm text-glow">Camera</h2>
        <div className="flex gap-1 flex-wrap justify-end">
          {(cam?.list?.length ? cam.list : [0, 1, 2].map((i) => ({ index: i, name: `Camera ${i}`, arm: false })))
            .map((c) => (
              <button
                key={c.index}
                className={`hud-tab ${!top && cam?.index === c.index ? 'hud-tab-active' : ''}`}
                onClick={() => { setTopView(false); if (cam?.index !== c.index) onCamera(c.index) }}
                title={c.name}
              >
                {c.arm ? '◉ ' : ''}{c.name.length > 16 ? c.name.slice(0, 15) + '…' : c.name}
              </button>
            ))}
          {overhead?.available && (
            <button className={`hud-tab ${top ? 'hud-tab-active' : ''}`} onClick={() => setTopView(true)}
                    title="Camera above the workspace">Top view</button>
          )}
        </div>
      </div>

      <div className="camera-frame relative flex-1 min-h-[240px] lg:min-h-0">
        {shown?.ok ? (
          <img key={top ? 'top' : 'arm'} src={top ? '/api/overhead.mjpg' : '/api/stream.mjpg'} alt={top ? 'Workspace from above' : 'Camera feed'}
               className="absolute inset-0 w-full h-full object-contain" />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-sm"
               style={{ color: 'var(--color-text-muted)' }}>
            {shown?.error || 'No image'}
          </div>
        )}
        <span className="corner tl" /><span className="corner tr" />
        <span className="corner bl" /><span className="corner br" />
      </div>

      {cam?.changed && (
        <p className="text-xs" style={{ color: 'var(--color-warning)' }}>
          Camera plugged/unplugged – Skylla restarts as soon as the arm is not active.
        </p>
      )}

      <div className="flex items-center justify-between text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        <span>
          Gesture: <span className="text-glow">{cam?.hand ? (GESTE[cam.gesture] ?? cam.gesture) : '–'}</span>
        </span>
        {status?.mode === 'folgen' && (status.gripping ? (
          <span className="text-glow">Grip: {status.grip_pct} % open</span>
        ) : (
          <span style={{ color: status.following ? 'var(--color-success)' : 'var(--color-warning)' }}>
            {status.following ? 'following your index finger' : 'waiting – point your index finger'}
          </span>
        ))}
      </div>
    </div>
  )
}
