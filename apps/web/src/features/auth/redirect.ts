/** A control character or a space: browsers drop tabs and newlines from a URL. */
function hasControlCharacter(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i)
    if (code <= 0x20 || code === 0x7f) return true
  }
  return false
}

/**
 * The page to return to after logging in, kept on this site: a path that starts with `/`,
 * and not `//` or `/\`, which browsers read as another host. A control character is refused
 * too, since `/\t/evil.example` loses its tab and becomes `//evil.example`. Anything else is `/`.
 */
export function safeRedirect(target: unknown): string {
  if (typeof target !== 'string' || !target.startsWith('/')) return '/'
  if (target.startsWith('//') || target.startsWith('/\\')) return '/'
  if (hasControlCharacter(target)) return '/'
  return target
}
