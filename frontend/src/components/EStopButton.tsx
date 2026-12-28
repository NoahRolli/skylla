// EStopButton — NOT-STOPP: schaltet sofort das Drehmoment aller Motoren ab
// Auch per Leertaste (überall auf der Seite, ausser beim Tippen in Eingabefeldern).
// Achtung: Der Arm fällt dann zusammen. Echter Not-Aus bleibt: 12-V-Stecker ziehen.

import { useEffect } from 'react'

interface Props {
  estop: boolean
  onStop: () => void
  onReset: () => void
}

export default function EStopButton({ estop, onStop, onReset }: Props) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLInputElement
      const typing = el?.tagName === 'TEXTAREA' || (el?.tagName === 'INPUT' && el.type !== 'range')
      if (e.code === 'Space' && !typing) {
        e.preventDefault()
        onStop()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onStop])

  return (
    <div className="flex items-center gap-3">
      {estop && (
        <button className="hud-btn" onClick={onReset} title="Release emergency stop">
          Reset
        </button>
      )}
      <button
        onClick={onStop}
        className={`estop ${estop ? 'estop-latched' : ''}`}
        title="Emergency stop (space bar)"
      >
        <span className="hud-title">E-Stop</span>
        <span className="estop-key">Space</span>
      </button>
    </div>
  )
}
