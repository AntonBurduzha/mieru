import { useCallback, useEffect, useState } from 'react'

export type Theme = 'light' | 'dark' | 'system'

// public/theme-init.js reads the same key before the first paint
export const THEME_KEY = 'mieru-theme'
const DARK_QUERY = '(prefers-color-scheme: dark)'

function isTheme(value: unknown): value is Theme {
  return value === 'light' || value === 'dark' || value === 'system'
}

function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY)
    return isTheme(value) ? value : 'system'
  } catch {
    return 'system'
  }
}

/** Puts the class "dark" on <html> when the theme, or the system's for "system", is dark. */
export function applyTheme(theme: Theme): void {
  const dark = theme === 'dark' || (theme === 'system' && window.matchMedia(DARK_QUERY).matches)
  document.documentElement.classList.toggle('dark', dark)
}

/** The theme the user chose, kept in localStorage; "system" follows the OS as it changes. */
export function useTheme() {
  const [theme, setThemeState] = useState<Theme>(storedTheme)

  const setTheme = useCallback((next: Theme) => {
    try {
      localStorage.setItem(THEME_KEY, next)
    } catch {
      // Storage off (a private window's quota): the choice lasts until the page closes
    }
    setThemeState(next)
  }, [])

  useEffect(() => {
    applyTheme(theme)
    if (theme !== 'system') return
    const media = window.matchMedia(DARK_QUERY)
    const follow = () => {
      applyTheme('system')
    }
    media.addEventListener('change', follow)
    return () => {
      media.removeEventListener('change', follow)
    }
  }, [theme])

  return { theme, setTheme }
}
