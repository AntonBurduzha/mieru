export function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function containing(text: string): RegExp {
  return new RegExp(escapeRegExp(text));
}

const normalized = (text: string) => text.replace(/\s+/g, ' ').trim();

// Only the element whose whole text reads `text` (or matches it), not its ancestors
export function reading(text: string | RegExp) {
  const matches = (content: string) =>
    typeof text === 'string' ? content === text : text.test(content);
  return (_content: string, element: Element | null): boolean => {
    const reads = (el: Element) => matches(normalized(el.textContent));
    return element !== null && reads(element) && !Array.from(element.children).some(reads);
  };
}
