import '@testing-library/jest-dom/vitest'

import { cleanup } from '@testing-library/react'
import { toast } from 'sonner'
import { afterAll, afterEach, beforeAll, beforeEach } from 'vitest'

import { stubColorScheme } from './media'
import { server } from './server'

// Node's Request refuses a relative URL; the browser resolves it against the page. The client's
// base URL is "" (same origin), so resolve against jsdom's location as a browser would
const NodeRequest = globalThis.Request
globalThis.Request = class extends NodeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    super(typeof input === 'string' ? new URL(input, window.location.href) : input, init)
  }
}

// jsdom has no ResizeObserver, which the chart measures its width with. Nothing resizes here,
// so a stub that never calls back leaves the chart at width 0: the tests read its table
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// An unexpected request is a failure, not a silent pass-through
beforeAll(() => {
  server.listen({ onUnhandledFrame: 'error' })
})

beforeEach(() => {
  stubColorScheme('light')
})

afterEach(() => {
  cleanup()
  // sonner keeps its toasts in a module-level store, which a new Toaster replays: clear it
  toast.dismiss()
  server.resetHandlers()
  localStorage.clear()
  document.documentElement.className = ''
})

afterAll(() => {
  server.close()
})
