// useTheme — Theme-Management (wie Pallas, siehe Design-Handoff)
// Speichert das aktive Theme in localStorage ('skylla-theme', eigener Key pro Programm)
// Setzt data-theme auf <html>, damit die CSS-Variablen greifen
// Neues Theme: Eintrag in THEMES + CSS-Block [data-theme="key"]

import { createContext, useContext, useState, useEffect } from 'react'
import type { ReactNode } from 'react'
import EosBackground from '../components/EosBackground'

export const THEMES = {
  eos: 'Eos',
  hud: 'HUD',
  hudDark: 'HUD Dark',
  dark: 'Dark',
} as const

export type ThemeKey = keyof typeof THEMES

interface ThemeContextType {
  theme: ThemeKey
  setTheme: (t: ThemeKey) => void
  themeLabel: string
}

const ThemeContext = createContext<ThemeContextType | null>(null)

// Neuer Schlüssel mit Eos 8: alle starten einmal im neuen Standard-Design
const STORAGE_KEY = 'skylla-theme-eos8'

function applyTheme(theme: ThemeKey) {
  document.documentElement.setAttribute('data-theme', theme)
}

function loadTheme(): ThemeKey {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    if (stored && stored in THEMES) return stored as ThemeKey
  } catch { /* localStorage gesperrt -> Standard */ }
  return 'eos'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeKey>(loadTheme)

  useEffect(() => {
    applyTheme(theme)
    try { localStorage.setItem(STORAGE_KEY, theme) } catch { /* egal */ }
  }, [theme])

  return (
    <ThemeContext.Provider value={{ theme, setTheme, themeLabel: THEMES[theme] }}>
      {theme === 'eos' && <EosBackground />}
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme(): ThemeContextType {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme muss innerhalb von ThemeProvider verwendet werden')
  return ctx
}
