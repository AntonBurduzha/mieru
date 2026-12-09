/**
 * jsdom has no matchMedia. This one answers `(prefers-color-scheme: dark)` with the scheme
 * given, and every other query with false. setup.ts installs a light system before each test.
 */
export function stubColorScheme(scheme: 'light' | 'dark'): void {
  window.matchMedia = (query: string): MediaQueryList => ({
    matches: scheme === 'dark' && query.includes('prefers-color-scheme: dark'),
    media: query,
    onchange: null,
    // Deprecated, but still part of the MediaQueryList type
    // eslint-disable-next-line @typescript-eslint/no-deprecated
    addListener: () => undefined,
    // eslint-disable-next-line @typescript-eslint/no-deprecated
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  })
}
