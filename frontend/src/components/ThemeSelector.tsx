// ThemeSelector — kompaktes Dropdown zum Wechseln des Designs (Kopfzeile)

import { useTheme, THEMES } from '../hooks/useTheme'
import type { ThemeKey } from '../hooks/useTheme'

export default function ThemeSelector() {
  const { theme, setTheme } = useTheme()
  return (
    <select
      value={theme}
      onChange={(e) => setTheme(e.target.value as ThemeKey)}
      className="hud-input"
      title="Theme"
      aria-label="Theme"
      style={{ width: 'auto', fontFamily: 'var(--font-heading)', fontSize: '0.7rem', padding: '6px 32px 6px 10px', cursor: 'pointer' }}
    >
      {Object.entries(THEMES).map(([key, label]) => (
        <option key={key} value={key}>{label}</option>
      ))}
    </select>
  )
}
