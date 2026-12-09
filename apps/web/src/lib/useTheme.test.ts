import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { useTheme } from '@/lib/useTheme'
import { stubColorScheme } from '@/test/media'

import themeInit from '../../public/theme-init.js?raw'

const html = document.documentElement

/** Runs public/theme-init.js as index.html's <head> does on a page load. */
function runThemeInit(): void {
  const script = document.createElement('script')
  script.textContent = themeInit
  document.head.append(script)
  script.remove()
}

describe('useTheme', () => {
  it('is "system" when nothing is saved', () => {
    const { result } = renderHook(() => useTheme())

    expect(result.current.theme).toBe('system')
  })

  it('dark sets the class on <html> and saves the choice', () => {
    const { result } = renderHook(() => useTheme())

    act(() => {
      result.current.setTheme('dark')
    })

    expect(result.current.theme).toBe('dark')
    expect(html).toHaveClass('dark')
    expect(localStorage.getItem('mieru-theme')).toBe('dark')
  })

  it('light removes the class, even on a dark system', () => {
    stubColorScheme('dark')
    html.classList.add('dark')
    const { result } = renderHook(() => useTheme())

    act(() => {
      result.current.setTheme('light')
    })

    expect(html).not.toHaveClass('dark')
    expect(localStorage.getItem('mieru-theme')).toBe('light')
  })

  it.each([
    ['dark', true],
    ['light', false],
  ] as const)('system follows a %s system', (scheme, dark) => {
    stubColorScheme(scheme)
    localStorage.setItem('mieru-theme', 'dark')
    const { result } = renderHook(() => useTheme())

    act(() => {
      result.current.setTheme('system')
    })

    expect(html.classList.contains('dark')).toBe(dark)
    expect(localStorage.getItem('mieru-theme')).toBe('system')
  })

  it('keeps the choice across a reload', () => {
    const first = renderHook(() => useTheme())
    act(() => {
      first.result.current.setTheme('dark')
    })
    first.unmount()

    // A new page: a fresh <html>, then theme-init.js, then the app
    html.className = ''
    runThemeInit()
    expect(html).toHaveClass('dark')
    const { result } = renderHook(() => useTheme())

    expect(result.current.theme).toBe('dark')
    expect(html).toHaveClass('dark')
  })
})

describe('theme-init.js', () => {
  it.each([
    ['dark', 'light', true],
    ['light', 'dark', false],
    ['system', 'dark', true],
    ['system', 'light', false],
    [null, 'dark', true],
    [null, 'light', false],
  ] as const)('with %s saved on a %s system, dark is %s', (saved, scheme, dark) => {
    stubColorScheme(scheme)
    if (saved) localStorage.setItem('mieru-theme', saved)

    runThemeInit()

    expect(html.classList.contains('dark')).toBe(dark)
  })
})
