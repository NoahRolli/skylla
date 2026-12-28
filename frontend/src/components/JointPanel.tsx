// JointPanel — die sechs Gelenke: Ist-Wert als Balken, Soll-Wert als Schieberegler
// Regler sind nur im Modus "Halten" aktiv. Senden gedrosselt (max. 10x/s), der Dienst glättet.

import { useRef, useState } from 'react'
import { JOINTS } from '../hooks/useSkylla'
import type { Status } from '../hooks/useSkylla'

interface Props {
  status: Status | null
  onJoint: (key: string, value: number) => void
}

function JointRow({ j, present, target, enabled, onJoint }: {
  j: (typeof JOINTS)[number]
  present: number | undefined
  target: number | undefined
  enabled: boolean
  onJoint: Props['onJoint']
}) {
  const [drag, setDrag] = useState<number | null>(null)
  const last = useRef(0)
  const value = drag ?? target ?? present ?? 0
  const pct = (v: number) => ((v - j.min) / (j.max - j.min)) * 100

  const change = (v: number) => {
    setDrag(v)
    const now = performance.now()
    if (now - last.current > 100) {
      last.current = now
      onJoint(j.key, v)
    }
  }
  const release = () => {
    if (drag !== null) onJoint(j.key, drag)
    setDrag(null)
  }

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between">
        <span className="hud-title text-[0.65rem]" style={{ color: 'var(--color-text-secondary)' }}>{j.label}</span>
        <span className="font-mono text-xs">
          <span className="text-glow">{present !== undefined ? present.toFixed(1) : '–'}</span>
          <span style={{ color: 'var(--color-text-muted)' }}> / {value.toFixed(0)}{j.key === 'gripper.pos' ? ' %' : '°'}</span>
        </span>
      </div>
      <div className="relative h-1" style={{ background: 'var(--color-bg-elevated)' }}>
        {present !== undefined && (
          <div className="absolute top-0 h-1 w-0.5 -ml-px"
               style={{ left: `${pct(present)}%`, background: 'var(--color-primary)',
                        boxShadow: 'var(--color-primary-glow)' }} />
        )}
      </div>
      <input
        type="range" className="hud-slider" min={j.min} max={j.max} step={1}
        value={value} disabled={!enabled}
        onChange={(e) => change(Number(e.target.value))}
        onPointerUp={release} onKeyUp={release}
      />
    </div>
  )
}

export default function JointPanel({ status, onJoint }: Props) {
  const enabled = status?.mode === 'halten'
  return (
    <div className="hud-card p-3 flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h2 className="hud-title text-sm text-glow">Joints</h2>
        <span className="text-[0.65rem]" style={{ color: 'var(--color-text-muted)' }}>
          {enabled ? 'Actual / target – sliders active' : 'Sliders only in Hold mode'}
        </span>
      </div>
      {JOINTS.map((j) => (
        <JointRow key={j.key} j={j} enabled={enabled}
                  present={status?.present[j.key]} target={status?.target[j.key]} onJoint={onJoint} />
      ))}
    </div>
  )
}
