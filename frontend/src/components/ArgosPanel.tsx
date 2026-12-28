// ArgosPanel — was Argos gerade sieht: Gesichter und Objekte
// Ohne Hand im Bild folgt Skylla (im Modus Folgen) deinem Gesicht – oder dem hier gewählten Objekt.
// Die Hand hat immer Vorrang.

import { useState } from 'react'
import ArgosLearn from './ArgosLearn'
import type { Status } from '../hooks/useSkylla'

const QUELLE: Record<string, string> = {
  hand: 'following your hand', gesicht: 'following your face', objekt: 'following the object', suche: 'searching …', '-': 'following no one',
}

interface Props {
  status: Status | null
  onTarget: (label: string | null) => void
}

export default function ArgosPanel({ status, onTarget }: Props) {
  const [offen, setOffen] = useState(false)
  const a = status?.argos
  const ziel = status?.target_label ?? null
  const bekannte = a?.faces.filter((f) => f.known) ?? []
  const unbekannte = (a?.faces.length ?? 0) - bekannte.length

  return (
    <div className="hud-card p-3 flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h2 className="hud-title text-sm text-glow">Argos</h2>
        <div className="flex items-center gap-3">
          {status?.mode === 'folgen' && (
            <span className="text-[0.65rem]" style={{ color: status.source === '-' ? 'var(--color-text-muted)' : 'var(--color-success)' }}>
              {QUELLE[status.source] ?? status.source}
            </span>
          )}
          <button className={`hud-btn-sm ${offen ? 'hud-tab-active' : ''}`} onClick={() => setOffen(!offen)}
                  title="Teach new faces and objects">
            {offen ? 'Close' : 'Learn ▾'}
          </button>
        </div>
      </div>

      <div className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        Faces:{' '}
        {!a?.face_ok ? <span style={{ color: 'var(--color-text-muted)' }}>off</span>
          : bekannte.length ? bekannte.map((f) => (
              <span key={f.name} className="text-glow mr-2">{f.name} ({Math.round(f.sim * 100)} %)</span>))
          : <span style={{ color: 'var(--color-text-muted)' }}>nobody recognized</span>}
        {unbekannte > 0 && <span className="ml-1" style={{ color: 'var(--color-text-muted)' }}>+{unbekannte} unknown</span>}
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="text-[0.65rem] hud-title" style={{ color: 'var(--color-text-muted)' }}>Follow when no hand is visible</span>
        <div className="flex flex-wrap gap-1.5">
          <button className={`hud-tab ${ziel === null ? 'hud-tab-active' : ''}`} onClick={() => onTarget(null)}>
            My face
          </button>
          {[...new Set([...(a?.objects ?? []), ...(ziel ? [ziel] : [])])].map((o) => (
            <button key={o} className={`hud-tab ${ziel === o ? 'hud-tab-active' : ''}`} onClick={() => onTarget(o)}>
              {o}
            </button>
          ))}
          {a?.obj_ok && !a.objects.length && (
            <span className="text-xs self-center" style={{ color: 'var(--color-text-muted)' }}>no objects in view</span>
          )}
        </div>
      </div>

      {a?.error && <p className="text-[0.65rem]" style={{ color: 'var(--color-warning)' }}>{a.error}</p>}

      {offen && <ArgosLearn status={status} />}
    </div>
  )
}
