// VoiceBar — Sprachbefehle: Mikrofon-Knopf (Taste M) oder Text eintippen.
// Der Browser nimmt auf, rechnet auf 16 kHz Mono um und schickt die Rohdaten an Skylla;
// erkannt wird lokal mit Whisper. Nichts geht ins Internet.
// Befehle: follow me · search for <thing> · stop · park · open/close gripper · emergency stop

import { useCallback, useEffect, useRef, useState } from 'react'
import { post } from '../hooks/useSkylla'
import type { Status } from '../hooks/useSkylla'

const RATE = 16000
const MAX_MS = 8000

interface Result { text: string; action: string; label: string | null; ok: boolean; message: string }
type Phase = 'idle' | 'listening' | 'thinking'

function resample(chunks: Float32Array[], from: number): Float32Array {
  const len = chunks.reduce((n, c) => n + c.length, 0)
  const all = new Float32Array(len)
  let o = 0
  for (const c of chunks) { all.set(c, o); o += c.length }
  if (from === RATE) return all
  const ratio = from / RATE
  const out = new Float32Array(Math.floor(len / ratio))
  for (let i = 0; i < out.length; i++) {           // Mittelwert über das Fenster = einfacher Tiefpass
    const a = Math.floor(i * ratio), b = Math.min(len, Math.floor((i + 1) * ratio))
    let sum = 0
    for (let j = a; j < b; j++) sum += all[j]
    out[i] = sum / Math.max(1, b - a)
  }
  return out
}

export default function VoiceBar({ status }: { status: Status | null }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState('')
  const [text, setText] = useState('')
  const rec = useRef<{ stop: () => void } | null>(null)
  const [level, setLevel] = useState(0)          // Lautstärke 0..1 für die Pegelanzeige

  const handle = (r: Result) => { setResult(r); setError('') }

  const send = useCallback(async (audio: Float32Array) => {
    setPhase('thinking')
    try {
      const r = await fetch('/api/voice', {
        method: 'POST', credentials: 'include',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: audio.buffer as ArrayBuffer,
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(data.detail ?? `Error ${r.status}`)
      handle(data as Result)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setPhase('idle')
    }
  }, [])

  const start = useCallback(async () => {
    if (rec.current) return
    setError('')
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      })
    } catch {
      setError('No microphone access – allow it in the browser')
      return
    }
    const ctx = new AudioContext()
    const src = ctx.createMediaStreamSource(stream)
    const proc = ctx.createScriptProcessor(4096, 1, 1)
    const chunks: Float32Array[] = []
    let glatt = 0
    proc.onaudioprocess = (e) => {
      const d = e.inputBuffer.getChannelData(0)
      chunks.push(new Float32Array(d))
      let sum = 0
      for (let i = 0; i < d.length; i++) sum += d[i] * d[i]
      const rms = Math.sqrt(sum / d.length)
      glatt = Math.max(rms, glatt * 0.8)                 // schnell rauf, langsam runter
      setLevel(Math.min(1, glatt * 8))
    }
    src.connect(proc)
    proc.connect(ctx.destination)
    const timer = window.setTimeout(() => rec.current?.stop(), MAX_MS)
    rec.current = {
      stop: () => {
        window.clearTimeout(timer)
        rec.current = null
        setLevel(0)
        proc.disconnect(); src.disconnect()
        stream.getTracks().forEach((t) => t.stop())
        const rate = ctx.sampleRate
        ctx.close().catch(() => {})
        send(resample(chunks, rate))
      },
    }
    setPhase('listening')
  }, [send])

  const toggle = useCallback(() => {
    if (rec.current) rec.current.stop()
    else if (phase === 'idle') start()
  }, [phase, start])

  // Taste M = Mikrofon an/aus (nicht beim Tippen in einem Feld)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (e.repeat || el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA') return
      if (e.key === 'm' || e.key === 'M') { e.preventDefault(); toggle() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle])

  const submitText = async (e: React.FormEvent) => {
    e.preventDefault()
    const t = text.trim()
    if (!t) return
    setPhase('thinking')
    try {
      handle(await post<Result>('/api/voice/text', { text: t }))
      setText('')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setPhase('idle')
    }
  }

  // Gefunden: Arm steht still und wartet auf "yes" / "no" (Knöpfe oder Sprache)
  const feedback = async (ok: boolean) => {
    setPhase('thinking')
    try {
      const r = await post<{ message: string }>('/api/search/feedback', { ok })
      handle({ text: ok ? 'yes' : 'no', action: ok ? 'confirm' : 'reject', label: null, ok: true, message: r.message })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setPhase('idle')
    }
  }

  const searching = status?.searching
  const autonomous = status?.autonomous
  const label = phase === 'listening' ? '● Stop' : phase === 'thinking' ? '…' : '🎙 Speak'

  return (
    <div className="hud-card p-3 flex flex-col gap-2 shrink-0">
      <div className="flex items-center gap-2">
        <button className={`hud-btn-sm shrink-0 ${phase === 'listening' ? 'hud-btn-primary animate-glow-pulse' : ''}`}
                onClick={toggle} disabled={phase === 'thinking'} title="Voice command (key M)">
          {label}
        </button>
        {phase === 'listening' && <Meter level={level} />}
        <form onSubmit={submitText} className="flex-1 min-w-0">
          <input className="hud-input w-full text-xs" value={text} onChange={(e) => setText(e.target.value)}
                 placeholder="or type: search for the cup · follow me · stop · park" maxLength={200} />
        </form>
      </div>
      {status?.found && (
        <div className="flex items-center gap-2">
          <span className="text-[0.75rem] flex-1 truncate" style={{ color: 'var(--color-warning)' }}>
            Found {status.target_label} – is it right?
          </span>
          <button className="hud-btn-sm" onClick={() => feedback(true)} disabled={phase !== 'idle'}>✓ Yes</button>
          <button className="hud-btn-sm hud-btn-danger" onClick={() => feedback(false)} disabled={phase !== 'idle'}>✗ No</button>
        </div>
      )}
      <p className="text-[0.7rem] truncate" style={{
        color: error || (result && !result.ok) ? 'var(--color-warning)' : 'var(--color-text-secondary)',
      }} title={error || result?.message}>
        {error
          ? error
          : autonomous && status?.target_label
            ? `${searching ? 'Searching for' : status.found ? 'Found' : 'Tracking'} ${status.target_label} · ${status.found ? 'say “yes” or “no”' : 'say “follow me” to take over'}`
            : result
              ? `“${result.text || '…'}” → ${result.message}`
              : 'Voice: follow me · search for … · stop · park · open/close gripper'}
      </p>
    </div>
  )
}

// Pegelanzeige: Balken, die beim Sprechen hoch- und runtergehen
function Meter({ level }: { level: number }) {
  const n = 7
  return (
    <div className="flex items-end gap-[2px] h-5 shrink-0" title="Microphone level" aria-label="Microphone level">
      {Array.from({ length: n }, (_, i) => {
        const mitte = 1 - Math.abs(i - (n - 1) / 2) / ((n - 1) / 2)   // mittlere Balken höher
        const h = Math.max(0.12, Math.min(1, level * (0.55 + 0.45 * mitte)))
        return (
          <span key={i} className="w-[3px] rounded-sm transition-[height] duration-75"
                style={{ height: `${h * 100}%`, background: 'var(--color-primary, #00d4ff)',
                         boxShadow: '0 0 6px var(--color-primary, #00d4ff)' }} />
        )
      })}
    </div>
  )
}
