// StatusBar — Verbindung zum Dienst, USB, Strom, Kamera, Zuschauer
// Jede Anzeige: Punkt (grün/gelb/rot) + Beschriftung

import type { Status } from '../hooks/useSkylla'

type Level = 'ok' | 'warn' | 'bad'

function Pill({ level, label, value }: { level: Level; label: string; value: string }) {
  const color = { ok: 'var(--color-success)', warn: 'var(--color-warning)', bad: 'var(--color-danger)' }[level]
  return (
    <div className="hud-card px-2 py-1 flex items-center gap-1.5 min-w-0">
      <span className="w-2 h-2 rounded-full shrink-0" style={{ background: color, boxShadow: `0 0 8px ${color}` }} />
      <span className="hud-title text-[0.6rem]" style={{ color: 'var(--color-text-muted)' }}>{label}</span>
      <span className="text-[0.7rem] truncate max-w-[10rem]" style={{ color: 'var(--color-text-secondary)' }} title={value}>{value}</span>
    </div>
  )
}

const STATE_TEXT: Record<string, string> = {
  kein_usb: 'Not plugged in',
  kein_strom: 'No power',
  bereit: 'Ready (relaxed)',
  aktiv: 'Active',
  notstopp: 'E-STOP',
}

export default function StatusBar({ status, online }: { status: Status | null; online: boolean }) {
  if (!online || !status) {
    return (
      <div className="flex flex-wrap gap-1.5">
        <Pill level="bad" label="Service" value="unreachable – is Skylla running?" />
      </div>
    )
  }
  const s = status.state
  const usb: Level = s === 'kein_usb' ? 'bad' : 'ok'
  const power: Level = s === 'kein_usb' ? 'warn' : s === 'kein_strom' ? 'bad' : 'ok'
  const arm: Level = s === 'notstopp' ? 'bad' : s === 'aktiv' ? 'ok' : 'warn'
  const cam = status.camera
  return (
    <div className="flex flex-wrap gap-1.5">
      <Pill level="ok" label="Service" value="connected" />
      <Pill level={usb} label="USB" value={status.port ?? 'no port'} />
      <Pill level={power} label="12 V" value={power === 'ok' ? 'on' : power === 'bad' ? 'off' : '–'} />
      <Pill level={arm} label="Arm" value={STATE_TEXT[s] ?? s} />
      <Pill level={cam.ok ? 'ok' : cam.sleeping ? 'warn' : 'bad'} label="Camera"
            value={cam.ok ? `${cam.index} · ${cam.fps} fps` : cam.sleeping ? 'sleeping' : cam.error} />
      <Pill level="ok" label="Viewers" value={String(status.viewers)} />
    </div>
  )
}
