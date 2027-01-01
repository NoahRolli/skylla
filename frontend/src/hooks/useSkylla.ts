// useSkylla — Live-Status über WebSocket (10 Hz) + Befehle per POST
// Verbindet sich bei Abbruch automatisch neu. Eine offene Verbindung zählt als "jemand schaut zu":
// schliesst der letzte Browser, hört der Arm im Modus Folgen auf zu folgen (Totmann).

import { useCallback, useEffect, useRef, useState } from 'react'

export type ArmState = 'kein_usb' | 'kein_strom' | 'bereit' | 'aktiv' | 'notstopp'
export type Mode = '-' | 'halten' | 'folgen' | 'parken'

export interface Status {
  state: ArmState
  mode: Mode
  error: string
  port: string | null
  estop: boolean
  present: Record<string, number>
  target: Record<string, number>
  following: boolean
  rest_saved: boolean
  limits?: Record<string, [number, number]>
  gripping: boolean
  grip_pct: number
  source: 'hand' | 'gesicht' | 'objekt' | 'suche' | '-'
  target_label: string | null
  autonomous?: boolean
  searching?: boolean
  found?: boolean
  argos: {
    faces: { name: string; sim: number; known: boolean }[]
    objects: string[]
    face_ok: boolean
    obj_ok: boolean
    error: string
    faces_learned: number
    objects_learned: number
    can_undo: boolean
  }
  viewers: number
  overhead?: { available: boolean; ok: boolean; error: string }
  camera: {
    ok: boolean; index: number; fps: number; error: string; gesture: string; hand: boolean
    list: { index: number; name: string; arm: boolean }[]
    changed: boolean
    sleeping?: boolean
    hand_side: 'links' | 'rechts' | '-'
    hand_select: 'links' | 'rechts' | 'beide'
  }
}

export const JOINTS: { key: string; label: string; min: number; max: number }[] = [
  { key: 'shoulder_pan.pos', label: 'Base', min: -110, max: 110 },
  { key: 'shoulder_lift.pos', label: 'Shoulder', min: -100, max: 100 },
  { key: 'elbow_flex.pos', label: 'Elbow', min: -100, max: 100 },
  { key: 'wrist_flex.pos', label: 'Wrist', min: -100, max: 100 },
  { key: 'wrist_roll.pos', label: 'Wrist roll', min: -170, max: 170 },
  { key: 'gripper.pos', label: 'Gripper', min: 0, max: 100 },
]

export class AuthError extends Error {}

export async function post<T = Status>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await r.json().catch(() => ({}))
  if (r.status === 401) throw new AuthError('Not logged in')
  if (!r.ok) throw new Error(data.detail ?? `Error ${r.status}`)
  return data as T
}

export type AuthState = 'pruefen' | 'ok' | 'login'

export function useSkylla() {
  const [status, setStatus] = useState<Status | null>(null)
  const [online, setOnline] = useState(false)
  const [message, setMessage] = useState('')
  const [auth, setAuth] = useState<AuthState>('pruefen')
  const [authEnabled, setAuthEnabled] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)

  // Login-Zustand prüfen (beim Start, nach Login, nach Verbindungsabbruch)
  const checkAuth = useCallback(async () => {
    try {
      const r = await fetch('/api/auth/check', { credentials: 'include' })
      if (r.ok) {
        const d = await r.json().catch(() => ({}))
        setAuthEnabled(Boolean(d.auth))
        setAuth('ok')
      } else if (r.status === 401) {
        setAuth('login')
      }
    } catch {
      /* Dienst nicht erreichbar – Zustand behalten, WebSocket versucht es weiter */
    }
  }, [])

  useEffect(() => { checkAuth() }, [checkAuth])

  // Live-Status nur, wenn eingeloggt
  useEffect(() => {
    if (auth !== 'ok') return
    let closed = false
    let retry: ReturnType<typeof setTimeout>
    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const ws = new WebSocket(`${proto}://${location.host}/ws`)
      wsRef.current = ws
      ws.onopen = () => setOnline(true)
      ws.onmessage = (e) => setStatus(JSON.parse(e.data))
      ws.onclose = () => {
        setOnline(false)
        if (closed) return
        checkAuth()                              // abgelaufen? -> Login-Seite
        retry = setTimeout(connect, 1500)
      }
      ws.onerror = () => ws.close()
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      wsRef.current?.close()
    }
  }, [auth, checkAuth])

  // Befehl senden, Fehlermeldung kurz anzeigen
  const send = useCallback(async (path: string, body?: unknown) => {
    try {
      setStatus(await post<Status>(path, body))
      setMessage('')
    } catch (e) {
      if (e instanceof AuthError) { setAuth('login'); return }
      setMessage((e as Error).message)
      setTimeout(() => setMessage(''), 4000)
    }
  }, [])

  const logout = useCallback(async () => {
    await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' }).catch(() => {})
    setStatus(null)
    setAuth('login')
  }, [])

  const loggedIn = useCallback(() => { checkAuth() }, [checkAuth])

  return { status, online, message, send, auth, authEnabled, logout, loggedIn }
}
