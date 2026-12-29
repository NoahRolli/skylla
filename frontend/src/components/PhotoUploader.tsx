// PhotoUploader — Fotos vom Mac oder iPhone in die Bibliothek laden
// Mehrere Dateien wählen (auf dem iPhone öffnet sich die Fotomediathek). Pro Foto optional
// einen Rahmen um den Gegenstand ziehen, sonst zählt das ganze Foto. Der Browser schneidet
// zu, verkleinert und wandelt in JPEG (auch HEIC vom iPhone) – erst dann wird hochgeladen.
// Fotos lassen sich auch einfach aus dem Finder hineinziehen; "All whole" übernimmt alle ohne Rahmen.

import { useEffect, useRef, useState } from 'react'

type Box = [number, number, number, number]
const MAX = 800   // längste Seite des Ausschnitts in px

function ladeBild(file: File): Promise<HTMLImageElement> {
  return new Promise((ok, fail) => {
    const img = new Image()
    img.onload = () => ok(img)
    img.onerror = () => fail(new Error(`Cannot read ${file.name}`))
    img.src = URL.createObjectURL(file)
  })
}

function zuschneiden(img: HTMLImageElement, box: Box | null): string {
  const [x1, y1, x2, y2] = box ?? [0, 0, 1, 1]
  const sx = Math.min(x1, x2) * img.naturalWidth, sy = Math.min(y1, y2) * img.naturalHeight
  const sw = Math.abs(x2 - x1) * img.naturalWidth, sh = Math.abs(y2 - y1) * img.naturalHeight
  const f = Math.min(1, MAX / Math.max(sw, sh))
  const c = document.createElement('canvas')
  c.width = Math.max(1, Math.round(sw * f))
  c.height = Math.max(1, Math.round(sh * f))
  c.getContext('2d')!.drawImage(img, sx, sy, sw, sh, 0, 0, c.width, c.height)
  return c.toDataURL('image/jpeg', 0.9)
}

interface Props { onUpload: (images: string[], kind: 'pos' | 'neg') => Promise<boolean>; busy: boolean; onlyExamples?: boolean }

export default function PhotoUploader({ onUpload, busy, onlyExamples = false }: Props) {
  const [files, setFiles] = useState<File[]>([])
  const [img, setImg] = useState<HTMLImageElement | null>(null)
  const [box, setBox] = useState<Box | null>(null)
  const [crops, setCrops] = useState<string[]>([])
  const [kind, setKind] = useState<'pos' | 'neg'>('pos')
  const [err, setErr] = useState('')
  const zieht = useRef(false)
  const [drueber, setDrueber] = useState(false)

  const dazu = (liste: FileList | null) => {
    const bilder = Array.from(liste ?? []).filter((f) => f.type.startsWith('image/') || /\.(heic|heif|jpe?g|png)$/i.test(f.name))
    if (bilder.length) { setErr(''); setFiles((f) => [...f, ...bilder]) }
  }

  // Alle wartenden Fotos ohne Rahmen übernehmen (nah fotografiert)
  const alleGanz = async () => {
    const neu: string[] = []
    for (const f of files) {
      try {
        const i = await ladeBild(f)
        neu.push(zuschneiden(i, null))
        URL.revokeObjectURL(i.src)
      } catch (e) { setErr((e as Error).message) }
    }
    setCrops((c) => [...c, ...neu])
    setFiles([])
  }

  // Nächstes Foto der Warteschlange laden
  useEffect(() => {
    setBox(null)
    if (!files.length) { setImg(null); return }
    ladeBild(files[0]).then(setImg).catch((e) => { setErr(e.message); setFiles((f) => f.slice(1)) })
  }, [files])

  const punkt = (e: React.PointerEvent<HTMLDivElement>): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect()
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)),
            Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]
  }

  const uebernehmen = () => {
    if (!img) return
    const b = box && Math.abs(box[2] - box[0]) > 0.02 && Math.abs(box[3] - box[1]) > 0.02 ? box : null
    setCrops((c) => [...c, zuschneiden(img, b)])
    URL.revokeObjectURL(img.src)
    setFiles((f) => f.slice(1))
  }

  const hochladen = async () => {
    if (await onUpload(crops, kind)) setCrops([])   // bei Fehler bleiben die Fotos zum erneuten Versuch
  }

  return (
    <div className="flex flex-col gap-2 p-2"
         style={{ border: `1px dashed ${drueber ? 'var(--color-warning)' : 'var(--color-border)'}`,
                  background: drueber ? 'rgba(255, 182, 92, 0.06)' : undefined }}
         onDragOver={(e) => { e.preventDefault(); setDrueber(true) }}
         onDragLeave={() => setDrueber(false)}
         onDrop={(e) => { e.preventDefault(); setDrueber(false); dazu(e.dataTransfer.files) }}>
      <div className="flex items-center gap-2 flex-wrap">
        <label className="hud-btn-sm cursor-pointer">
          + Add photos
          <input type="file" accept="image/*" multiple className="hidden"
                 onChange={(e) => { dazu(e.target.files); e.target.value = '' }} />
        </label>
        <button className={`hud-btn-sm ${kind === 'pos' ? 'hud-tab-active' : ''}`} onClick={() => setKind('pos')}>Examples</button>
        {!onlyExamples && <button className={`hud-btn-sm ${kind === 'neg' ? 'hud-tab-active' : ''}`} onClick={() => setKind('neg')}>Counter-examples</button>}
        {files.length > 0 ? (
          <>
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{files.length} to crop</span>
            <button className="hud-btn-sm" onClick={alleGanz}>All whole ({files.length})</button>
          </>
        ) : (
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>… or drop photos here</span>
        )}
      </div>

      {img && (
        <>
          <div className="relative select-none touch-none cursor-crosshair self-start max-w-full"
               onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); zieht.current = true; const [x, y] = punkt(e); setBox([x, y, x, y]) }}
               onPointerMove={(e) => { if (zieht.current && box) { const [x, y] = punkt(e); setBox([box[0], box[1], x, y]) } }}
               onPointerUp={() => { zieht.current = false }}>
            <img src={img.src} alt="" draggable={false} className="block max-h-[45vh] max-w-full"
                 style={{ border: '1px solid var(--color-border)' }} />
            {box && (
              <div className="absolute pointer-events-none" style={{
                left: `${Math.min(box[0], box[2]) * 100}%`, top: `${Math.min(box[1], box[3]) * 100}%`,
                width: `${Math.abs(box[2] - box[0]) * 100}%`, height: `${Math.abs(box[3] - box[1]) * 100}%`,
                border: '2px solid var(--color-warning)' }} />
            )}
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs flex-1" style={{ color: 'var(--color-text-muted)' }}>
              Drag a box around the object – or keep the whole photo
            </span>
            <button className="hud-btn-sm" onClick={() => { URL.revokeObjectURL(img.src); setFiles((f) => f.slice(1)) }}>Skip</button>
            <button className="hud-btn-sm hud-btn-primary" onClick={uebernehmen}>{box ? 'Use box' : 'Use whole photo'}</button>
          </div>
        </>
      )}

      {crops.length > 0 && (
        <div className="flex items-center gap-2 flex-wrap">
          {crops.map((c, i) => <img key={i} src={c} alt="" className="h-12 w-12 object-cover" style={{ border: '1px solid var(--color-border)' }} />)}
          <button className="hud-btn-sm hud-btn-primary" onClick={hochladen} disabled={busy}>
            Upload {crops.length} as {kind === 'pos' ? 'examples' : 'counter-examples'}
          </button>
          <button className="hud-btn-sm" onClick={() => setCrops([])} disabled={busy}>Discard</button>
        </div>
      )}
      {err && <p className="text-xs" style={{ color: 'var(--color-danger)' }}>{err}</p>}
    </div>
  )
}
