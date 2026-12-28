// LoginPage — Anmeldung wie bei Pallas: nur Passwort, HUD-Karte
// Der Not-Stopp bleibt auch hier erreichbar (der Endpunkt ist bewusst ohne Login offen).

import { useState } from 'react'

interface Props {
  onSuccess: () => void
  onEstop: () => void
}

export default function LoginPage({ onSuccess, onEstop }: Props) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleLogin = async () => {
    setError('')
    setLoading(true)
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ password }),
      })
      if (res.ok) {
        setPassword('')
        onSuccess()
        return
      }
      const data = await res.json().catch(() => ({}))
      setError(data.detail || 'Login failed')
    } catch {
      setError('Skylla unreachable')
    }
    setLoading(false)
  }

  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-6 hud-grid-bg"
         style={{ background: 'var(--color-bg-deep)' }}>
      <div className="hud-card p-8 w-full max-w-sm animate-fade-in">
        <div className="flex items-center justify-center gap-3 mb-6">
          <img src="/skylla.svg" alt="" className="w-8 h-8" />
          <h1 className="eos-title hud-title text-2xl" style={{ color: 'var(--color-primary)' }}>SKYLLA</h1>
        </div>

        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && password) handleLogin() }}
          placeholder="Password"
          autoFocus
          autoComplete="current-password"
          className="hud-input w-full mb-4"
        />

        {error && (
          <p className="text-sm mb-4" style={{ color: 'var(--color-danger)' }}>{error}</p>
        )}

        <button onClick={handleLogin} disabled={!password || loading}
                className="hud-btn hud-btn-primary w-full">
          {loading ? '…' : 'Log in'}
        </button>
      </div>

      <button className="hud-btn hud-btn-danger" onClick={onEstop} title="Emergency stop – works without login">
        E-Stop
      </button>
    </div>
  )
}
