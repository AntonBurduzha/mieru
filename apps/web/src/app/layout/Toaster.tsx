import type { CSSProperties } from 'react';
import { Toaster as Sonner } from 'sonner';

// sonner's own CSS variables, pointed at the design tokens
const tokens = {
  '--normal-bg': 'var(--popover)',
  '--normal-text': 'var(--popover-foreground)',
  '--normal-border': 'var(--border)',
} as CSSProperties;

export function Toaster() {
  return <Sonner position="bottom-right" style={tokens} />;
}
