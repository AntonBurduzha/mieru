/** A pattern that matches any text holding `text` as it is, for matchers that take a RegExp. */
export function containing(text: string): RegExp {
  return new RegExp(text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
}
