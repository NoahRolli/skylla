// Library — Argos-Bibliothek: Gegenstände mit Kategorie und Name, Fotos pro Gegenstand
// Links die Gegenstände nach Kategorie, rechts die Fotos (Beispiele und Gegenbeispiele).
// Fotos hochladen (Mac oder iPhone), schlechte löschen. Nach jeder Änderung rechnet Skylla
// die Vergleichswerte des Gegenstands neu. Später wandert das in ein eigenes Argos-Interface.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { AuthError, post } from '../hooks/useSkylla'
import PhotoUploader from './PhotoUploader'

interface Item { id: string; name: string; category: string; pos: number; neg: number }
interface Photos { pos: string[]; neg: string[] }
const GENUG = 15   // ab so vielen Beispielen gilt ein Gegenstand als gut abgedeckt

async function get<T>(path: string): Promise<T> {
  const r = await fetch(path, { credentials: 'include' })
  const d = await r.json().catch(() => ({}))
  if (r.status === 401) throw new AuthError('Not logged in')
  if (!r.ok) throw new Error(d.detail ?? `Error ${r.status}`)
  return d as T
}

export default function Library({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<Item[]>([])
  const [sel, setSel] = useState<string | null>(null)
  const [photos, setPhotos] = useState<Photos>({ pos: [], neg: [] })
  const [neu, setNeu] = useState({ category: '', name: '' })
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const run = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true)
    try { await fn() } catch (e) { setMsg(e instanceof AuthError ? 'Please log in again' : (e as Error).message) }
    setBusy(false)
  }, [])

  useEffect(() => { run(async () => setItems((await get<{ items: Item[] }>('/api/library')).items)) }, [run])
  useEffect(() => {
    if (sel) run(async () => setPhotos(await get<Photos>(`/api/library/${sel}`)))
  }, [sel, run])

  const gruppen = useMemo(() => {
    const g: Record<string, Item[]> = {}
    for (const it of items) (g[it.category] ??= []).push(it)
    return Object.entries(g).sort(([a], [b]) => a.localeCompare(b))
  }, [items])
  const item = items.find((i) => i.id === sel)
  const gesicht = !!item?.id.startsWith('face-')

  const anlegen = () => run(async () => {
    const r = await post<{ id: string; items: Item[] }>('/api/library/item', neu)
    setItems(r.items); setSel(r.id); setNeu({ category: neu.category, name: '' })
  })
  const verschieben = (category: string) => run(async () => {
    if (!item) return
    setItems((await post<{ items: Item[] }>('/api/library/item', { category, name: item.name })).items)
  })
  // In 10er-Paketen hochladen; true nur, wenn alles gespeichert wurde (sonst bleiben die Fotos stehen)
  const hochladen = async (images: string[], kind: 'pos' | 'neg'): Promise<boolean> => {
    setBusy(true)
    let fertig = 0
    try {
      for (let i = 0; i < images.length; i += 10) {
        const r = await post<{ items: Item[] }>('/api/library/upload', { id: sel, kind, images: images.slice(i, i + 10) })
        setItems(r.items)
        fertig = Math.min(images.length, i + 10)
        setMsg(`Uploading … ${fertig}/${images.length}`)
      }
      setMsg(`${images.length} photo(s) added`)
      return true
    } catch (e) {
      setMsg(`Upload stopped after ${fertig} of ${images.length}: ${e instanceof AuthError ? 'please log in again' : (e as Error).message}`)
      return false
    } finally {
      if (sel) setPhotos(await get<Photos>(`/api/library/${sel}`).catch(() => photos))
      setBusy(false)
    }
  }
  const loeschen = (kind: 'pos' | 'neg', file: string) => run(async () => {
    const r = await post<{ items: Item[] }>('/api/library/delete_photo', { id: sel, kind, file })
    setItems(r.items)
    setPhotos((p) => ({ ...p, [kind]: p[kind].filter((f) => f !== file) }))
  })
  const objektLoeschen = () => run(async () => {
    if (!item || !window.confirm(`Delete "${item.name}" with all photos?`)) return
    setItems((await post<{ items: Item[] }>('/api/library/delete_item', { id: item.id })).items)
    setSel(null)
  })

  const galerie = (kind: 'pos' | 'neg') => (
    <div className="flex flex-wrap gap-2">
      {photos[kind].map((f) => (
        <div key={f} className="relative group">
          <img src={`/api/library/photo/${sel}/${kind}/${encodeURIComponent(f)}`} alt="" loading="lazy"
               className="h-20 w-20 object-cover" style={{ border: '1px solid var(--color-border)' }} />
          <button className="absolute top-0 right-0 px-1 text-xs opacity-0 group-hover:opacity-100"
                  style={{ background: 'var(--color-bg-deep)', color: 'var(--color-danger)' }}
                  onClick={() => loeschen(kind, f)} disabled={busy} title="Delete photo">×</button>
        </div>
      ))}
      {!photos[kind].length && <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>none yet</span>}
    </div>
  )

  return (
    <div className="fixed inset-0 z-50 p-4 flex" style={{ background: 'rgba(2, 6, 12, 0.92)' }}>
      <div className="hud-card flex-1 flex flex-col min-h-0">
        <header className="flex items-center gap-3 p-3" style={{ borderBottom: '1px solid var(--color-border)' }}>
          <h2 className="hud-title text-base flex-1">Argos library</h2>
          {msg && <span className="text-xs truncate" style={{ color: 'var(--color-text-secondary)' }}>{msg}</span>}
          <button className="hud-btn-sm" onClick={onClose}>Close</button>
        </header>
        <div className="flex-1 min-h-0 grid grid-cols-[260px_1fr]">
          <aside className="overflow-y-auto p-3 flex flex-col gap-3" style={{ borderRight: '1px solid var(--color-border)' }}>
            <div className="flex flex-col gap-1">
              <input className="hud-input !py-1 text-sm" placeholder="Category, e.g. Lego minifigure" list="lib-cats"
                     value={neu.category} onChange={(e) => setNeu({ ...neu, category: e.target.value })} />
              <datalist id="lib-cats">{gruppen.map(([c]) => <option key={c} value={c} />)}</datalist>
              <div className="flex gap-1">
                <input className="hud-input !py-1 text-sm" placeholder="Name, e.g. Iron Man" value={neu.name}
                       onChange={(e) => setNeu({ ...neu, name: e.target.value })}
                       onKeyDown={(e) => { if (e.key === 'Enter') anlegen() }} />
                <button className="hud-btn-sm" onClick={anlegen} disabled={busy || !neu.name.trim()}>Add</button>
              </div>
            </div>
            {!items.some((i) => i.id === 'background') && (
              <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                Tip: add an object named <b>Background</b> with photos of the empty table, cutting mat, wall …
                They count as counter-examples for every object.
              </p>
            )}
            {gruppen.map(([cat, list]) => (
              <div key={cat} className="flex flex-col">
                <span className="text-xs mb-1" style={{ color: 'var(--color-text-muted)' }}>{cat}</span>
                {list.map((it) => (
                  <button key={it.id} onClick={() => setSel(it.id)}
                          className={`hud-tab !min-h-0 !py-1.5 text-left flex justify-between ${sel === it.id ? 'hud-tab-active' : ''}`}>
                    <span className="truncate">{it.name}</span>
                    <span className="text-xs" style={{ color: it.pos < GENUG ? 'var(--color-warning)' : 'var(--color-text-muted)' }}>
                      {it.pos}{it.neg ? ` / −${it.neg}` : ''}
                    </span>
                  </button>
                ))}
              </div>
            ))}
          </aside>
          <section className="overflow-y-auto p-4 flex flex-col gap-4">
            {!item && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Pick an object on the left or add a new one.</p>}
            {item && (
              <>
                <div className="flex items-center gap-3 flex-wrap">
                  <h3 className="hud-title text-lg">{item.name}</h3>
                  {!gesicht && <input className="hud-input !py-1 text-sm !w-56" list="lib-cats" defaultValue={item.category} key={item.id}
                         onBlur={(e) => { if (e.target.value.trim() && e.target.value !== item.category) verschieben(e.target.value) }}
                         title="Category" />}
                  <span className="text-xs flex-1" style={{ color: item.pos < GENUG ? 'var(--color-warning)' : 'var(--color-text-muted)' }}>
                    {item.pos < GENUG ? `${item.pos} examples – aim for ${GENUG}+: different angles, light, backgrounds`
                      : `${item.pos} examples – well covered`}
                  </span>
                  <button className="hud-btn-sm hud-btn-danger" onClick={objektLoeschen} disabled={busy}>Delete object</button>
                </div>
                {item.id === 'background' && (
                  <p className="text-xs" style={{ color: 'var(--color-warning)' }}>
                    Background: these photos are never a match for any object – empty table, mat, wall, hands …
                  </p>
                )}
                {gesicht && (
                  <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                    Face: upload whole photos (“All whole”) – Argos finds the face itself. Photos without a visible face are skipped.
                  </p>
                )}
                <PhotoUploader onUpload={hochladen} busy={busy} onlyExamples={gesicht} />
                <div className="flex flex-col gap-2">
                  <span className="text-sm hud-title">Examples ({photos.pos.length})</span>
                  {galerie('pos')}
                </div>
                {!gesicht && <div className="flex flex-col gap-2">
                  <span className="text-sm hud-title">Counter-examples ({photos.neg.length})</span>
                  <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                    Things that were mistaken for {item.name} (e.g. from “no, wrong”). They are never counted as a match.
                  </span>
                  {galerie('neg')}
                </div>}
              </>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
