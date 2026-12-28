// ArgosLearn — Gesichter und Gegenstände direkt aus Skylla in Argos einlernen
// 1. Schnappschuss: das letzte Kamerabild wird eingefroren, alles Erkannte nummeriert
// 2. Bei der gewünschten Nummer einen Namen eingeben und "Lernen" drücken
// Gesichter landen in Argos' Face-DB, Gegenstände im Few-Shot-Speicher (als "eigene" Objekte).
// Tipp: mehrere Schnappschüsse aus verschiedenen Winkeln machen das Erkennen zuverlässiger.
// Ohne Nummer (YOLO kennt den Gegenstand nicht, z. B. Lego-Figur): Rahmen ins Bild ziehen,
// Namen eingeben, "Learn box" – dann findet ihn die freie Suche ("find …").

import { useRef, useState } from 'react'
import { AuthError, post } from '../hooks/useSkylla'
import type { Status } from '../hooks/useSkylla'

interface Item { nr: number; kind: 'face' | 'object'; yolo: string; label: string; vorschlag: string }
interface Snap { image: string; items: Item[] }

export default function ArgosLearn({ status }: { status: Status | null }) {
  const [snap, setSnap] = useState<Snap | null>(null)
  const [namen, setNamen] = useState<Record<number, string>>({})
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  // Gezogener Rahmen als Anteil 0..1 des Bildes: [x1, y1, x2, y2]
  const [box, setBox] = useState<[number, number, number, number] | null>(null)
  const [boxName, setBoxName] = useState('')
  const zieht = useRef(false)

  const punkt = (e: React.PointerEvent<HTMLDivElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect()
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)),
            Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]
  }
  const ziehStart = (e: React.PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId)
    const [x, y] = punkt(e)
    zieht.current = true
    setBox([x, y, x, y])
  }
  const ziehen = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!zieht.current || !box) return
    const [x, y] = punkt(e)
    setBox([box[0], box[1], x, y])
  }
  const ziehEnde = () => { zieht.current = false }

  const boxLernen = () => run(async () => {
    if (!box) return
    const r = await post<{ message: string }>('/api/argos/learn_box', { box, label: boxName })
    setMsg(r.message)
    setBox(null)
  })

  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    try { await fn() } catch (e) {
      setMsg(e instanceof AuthError ? 'Please log in again' : (e as Error).message)
    }
    setBusy(false)
  }

  const schnappschuss = () => run(async () => {
    const s = await post<Snap>('/api/argos/snapshot')
    setSnap(s)
    setBox(null)
    setNamen(Object.fromEntries(s.items.map((i) => [i.nr, i.vorschlag])))
    setMsg(s.items.length ? '' : 'Nothing detected – try a different angle')
  })

  const lernen = (nr: number) => run(async () => {
    const r = await post<{ message: string }>('/api/argos/learn', { nr, label: namen[nr] ?? '' })
    setMsg(r.message)
  })

  const rueckgaengig = () => run(async () => {
    const r = await post<{ message: string }>('/api/argos/undo')
    setMsg(r.message)
  })

  const a = status?.argos
  return (
    <div className="flex flex-col gap-3 pt-3" style={{ borderTop: '1px solid var(--color-border)' }}>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="text-[0.65rem]" style={{ color: 'var(--color-text-muted)' }}>
          Learned: {a?.faces_learned ?? 0} face images · {a?.objects_learned ?? 0} custom objects
        </span>
        <div className="flex gap-2">
          <button className="hud-btn-sm" onClick={rueckgaengig} disabled={busy || !a?.can_undo}>Undo</button>
          <button className="hud-btn hud-btn-primary" onClick={schnappschuss} disabled={busy}>Snapshot</button>
        </div>
      </div>

      {snap?.image && (
        <div className="relative select-none touch-none cursor-crosshair"
             onPointerDown={ziehStart} onPointerMove={ziehen} onPointerUp={ziehEnde}>
          <img src={snap.image} alt="Snapshot" className="w-full block" draggable={false}
               style={{ border: '1px solid var(--color-border)' }} />
          {box && (
            <div className="absolute pointer-events-none" style={{
              left: `${Math.min(box[0], box[2]) * 100}%`, top: `${Math.min(box[1], box[3]) * 100}%`,
              width: `${Math.abs(box[2] - box[0]) * 100}%`, height: `${Math.abs(box[3] - box[1]) * 100}%`,
              border: '2px solid var(--color-warning)' }} />
          )}
        </div>
      )}
      {snap?.image && (
        <div className="flex items-center gap-2">
          <span className="text-[0.65rem] w-26 shrink-0" style={{ color: 'var(--color-text-muted)' }}>
            {box ? 'Box' : 'No number? Drag a box'}
          </span>
          <input className="hud-input !py-1 text-sm" value={boxName} disabled={!box}
                 placeholder="e.g. Iron Man" onChange={(e) => setBoxName(e.target.value)}
                 onKeyDown={(e) => { if (e.key === 'Enter') boxLernen() }} />
          <button className="hud-btn-sm" onClick={boxLernen} disabled={busy || !box || !boxName.trim()}>
            Learn box
          </button>
        </div>
      )}

      {snap?.items.map((it) => (
        <div key={it.nr} className="flex items-center gap-2">
          <span className="hud-title text-xs w-6 text-center"
                style={{ color: it.kind === 'face' ? 'var(--color-success)' : 'var(--color-warning)' }}>{it.nr}</span>
          <span className="text-[0.65rem] w-20 shrink-0 truncate" style={{ color: 'var(--color-text-muted)' }}>
            {it.kind === 'face' ? 'Face' : it.yolo}
          </span>
          <input className="hud-input !py-1 text-sm" value={namen[it.nr] ?? ''}
                 placeholder={it.kind === 'face' ? 'Name, e.g. Noah' : 'e.g. screwdriver'}
                 onChange={(e) => setNamen({ ...namen, [it.nr]: e.target.value })}
                 onKeyDown={(e) => { if (e.key === 'Enter') lernen(it.nr) }} />
          <button className="hud-btn-sm" onClick={() => lernen(it.nr)} disabled={busy || !namen[it.nr]?.trim()}>
            Learn
          </button>
        </div>
      ))}

      {msg && <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{msg}</p>}
    </div>
  )
}
