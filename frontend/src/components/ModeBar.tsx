// ModeBar — Modi: Halten (aufrichten, Regler frei), Folgen (Hand), Parken (sanft hinlegen, dann locker)

import type { Mode, Status } from '../hooks/useSkylla'

const MODES: { key: Exclude<Mode, '-'>; label: string; hint: string }[] = [
  { key: 'halten', label: 'Hold', hint: 'Stands up, joints via sliders' },
  { key: 'folgen', label: 'Follow', hint: 'Index finger = follow · open/close hand = gripper · no hand: follows your face (or the selected object)' },
  { key: 'parken', label: 'Park', hint: 'Lies down gently, then torque off' },
]

interface Props {
  status: Status | null
  onMode: (m: string) => void
  onSaveRest: () => void
  onHand: (hand: string) => void
}

const HAENDE: { key: 'links' | 'rechts' | 'beide'; label: string }[] = [
  { key: 'links', label: 'Left' }, { key: 'rechts', label: 'Right' }, { key: 'beide', label: 'Both' },
]

export default function ModeBar({ status, onMode, onSaveRest, onHand }: Props) {
  const s = status?.state
  const canStart = s === 'bereit' || s === 'aktiv'
  return (
    <div className="hud-card p-3 flex flex-col gap-2 shrink-0">
      <h2 className="hud-title text-sm text-glow">Mode</h2>
      <div className="grid grid-cols-3 gap-2">
        {MODES.map((m) => {
          const active = status?.mode === m.key
          const disabled = !canStart || (m.key === 'parken' && s !== 'aktiv')
          return (
            <button key={m.key} disabled={disabled} onClick={() => onMode(m.key)}
                    className={`hud-btn ${active ? 'hud-btn-primary animate-glow-pulse' : ''}`}>
              {m.label}
            </button>
          )
        })}
      </div>
      <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
        {MODES.find((m) => m.key === status?.mode)?.hint ??
          (s === 'notstopp' ? 'Emergency stop active – reset at the top.' :
           canStart ? 'Arm is relaxed. Turn the camera to 12 o\'clock before starting.' :
           'Waiting for arm …')}
      </p>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[0.65rem] hud-title" style={{ color: 'var(--color-text-muted)' }}>
          Controlling hand{status?.camera.hand_side && status.camera.hand_side !== '-' ? ` · detected: ${status.camera.hand_side === 'links' ? 'left' : 'right'}` : ''}
        </span>
        <div className="flex gap-1">
          {HAENDE.map((h) => (
            <button key={h.key} onClick={() => onHand(h.key)}
                    className={`hud-tab ${status?.camera.hand_select === h.key ? 'hud-tab-active' : ''}`}>
              {h.label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-2 pt-1" style={{ borderTop: '1px solid var(--color-border)' }}>
        <span className="text-[0.65rem]" style={{ color: status?.rest_saved ? 'var(--color-text-muted)' : 'var(--color-warning)' }}>
          {status?.rest_saved ? 'Rest pose saved' : 'No rest pose – fold the arm down by hand and save'}
        </span>
        <button className="hud-btn-sm" disabled={s !== 'bereit'} onClick={onSaveRest}
                title="Only while the arm lies relaxed and folded">
          Save rest pose
        </button>
      </div>
    </div>
  )
}
