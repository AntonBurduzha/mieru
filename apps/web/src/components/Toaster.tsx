import type { CSSProperties } from 'react'
import { Toaster as Sonner } from 'sonner'

// sonner's own colours, pointed at the design tokens, so toasts follow the theme's class
const tokens = {
  '--normal-bg': 'var(--popover)',
  '--normal-text': 'var(--popover-foreground)',
  '--normal-border': 'var(--border)',
} as CSSProperties

/** Where mutations report success or failure (frontend.md section 9). */
export function Toaster() {
  return <Sonner position="bottom-right" style={tokens} />
}
