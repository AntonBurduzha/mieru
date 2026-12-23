function hasControlCharacter(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code <= 0x20 || code === 0x7f) return true;
  }
  return false;
}

// Browsers read `//` and `/\` as another host, and drop tabs and newlines from a URL, so
// `/\t/evil.example` becomes `//evil.example`
export function safeRedirect(target: unknown): string {
  if (typeof target !== 'string' || !target.startsWith('/')) return '/';
  if (target.startsWith('//') || target.startsWith('/\\')) return '/';
  if (hasControlCharacter(target)) return '/';
  return target;
}
