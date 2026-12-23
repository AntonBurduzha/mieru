// jsdom has no matchMedia: this one matches only `(prefers-color-scheme: dark)`, when dark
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
  });
}
