import { type AnyRouter, createMemoryHistory } from '@tanstack/react-router'
import { cleanup, screen } from '@testing-library/react'
import { http } from 'msw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type * as FaroModule from '@/lib/faro'
import {
  errorResponse,
  internalError,
  makeMe,
  makeSite,
  meHandler,
  sitesHandlers,
} from '@/test/handlers'
import { server } from '@/test/server'

// The started Faro is module state, so each test imports a fresh faro.ts
const sdk = {
  api: {
    pushError: vi.fn<(error: Error) => void>(),
    pushEvent: vi.fn<(name: string, attributes?: Record<string, string>) => void>(),
    setView: vi.fn<(view: { name: string }) => void>(),
    setUser: vi.fn<(user: unknown) => void>(),
  },
  initializeFaro: vi.fn<(config: StartConfig) => unknown>(),
  getWebInstrumentations: vi.fn<(options?: { captureConsole?: boolean }) => unknown[]>(),
}

const WEB_INSTRUMENTATIONS = { instrumentations: 'web' }
const COLLECTOR = 'https://faro-collector.test/collect/0123456789abcdef'

interface StartConfig {
  url?: string
  app?: { name?: string; version?: string; environment?: string }
  user?: unknown
  instrumentations?: unknown[]
  sessionTracking?: { persistent?: boolean }
  trackGeolocation?: boolean
  ignoreErrors?: (string | RegExp)[]
  beforeSend?: (item: unknown) => unknown
}

function sdkModule() {
  return {
    initializeFaro: sdk.initializeFaro,
    getWebInstrumentations: sdk.getWebInstrumentations,
    faro: { api: sdk.api },
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  sdk.initializeFaro.mockImplementation(() => ({ api: sdk.api }))
  sdk.getWebInstrumentations.mockImplementation(() => [WEB_INSTRUMENTATIONS])
  vi.resetModules()
  vi.doMock('@grafana/faro-web-sdk', sdkModule)
})

async function loadFaro() {
  return import('@/lib/faro')
}

async function testRouter(path = '/login') {
  const { createAppRouter } = await import('@/router')
  const { createTestQueryClient } = await import('@/test/render')
  return createAppRouter({
    queryClient: createTestQueryClient(),
    history: createMemoryHistory({ initialEntries: [path] }),
  })
}

async function startedFaro() {
  localStorage.setItem('mieru_faro', 'on')
  const faro = await loadFaro()
  await faro.startFaro(await testRouter(), COLLECTOR)
  return faro
}

function startConfig(): StartConfig {
  expect(sdk.initializeFaro).toHaveBeenCalledOnce()
  const config = sdk.initializeFaro.mock.calls[0]?.[0]
  if (config === undefined) throw new Error('initializeFaro got no config')
  return config
}

function pushedEvents() {
  return sdk.api.pushEvent.mock.calls.map(([name, attributes]) => ({ name, attributes }))
}

function viewNames(): string[] {
  return sdk.api.setView.mock.calls.map(([view]) => view.name)
}

describe('shouldStart', () => {
  it.each([
    ['https://mieru.example/sites', true],
    ['http://mieru.example/sites', false],
    ['http://localhost:3000/sites', false],
    ['https://localhost/sites', false],
    ['file:///Users/ana/dist/index.html', false],
  ])('starts on %s: %s', async (href, expected) => {
    const { shouldStart } = await loadFaro()

    expect(shouldStart(new URL(href), localStorage)).toBe(expected)
  })

  it.each([
    'http://localhost:3000/sites',
    'https://localhost/sites',
    'file:///Users/ana/dist/index.html',
  ])('starts on %s when localStorage.mieru_faro is "on"', async (href) => {
    localStorage.setItem('mieru_faro', 'on')
    const { shouldStart } = await loadFaro()

    expect(shouldStart(new URL(href), localStorage)).toBe(true)
  })

  it('starts not on localhost when mieru_faro holds anything but "on"', async () => {
    localStorage.setItem('mieru_faro', 'true')
    const { shouldStart } = await loadFaro()

    expect(shouldStart(new URL('http://localhost:3000/sites'), localStorage)).toBe(false)
  })
})

describe('startFaro', () => {
  it('starts with the collector URL, the app name and the page host as environment', async () => {
    await startedFaro()

    const config = startConfig()
    expect(config.url).toBe(COLLECTOR)
    expect(config.app).toMatchObject({
      name: 'mieru-web',
      environment: window.location.hostname,
    })
    expect(config.app?.version).toEqual(expect.stringMatching(/\S/))
  })

  describe('the version, from index.html', () => {
    afterEach(() => {
      document.head.querySelector('meta[name="mieru-version"]')?.remove()
    })

    it.each([
      ['the commit the build wrote', '3f2c9ab', '3f2c9ab'],
      ['dev for the placeholder a build without VITE_GIT_SHA leaves', '%VITE_GIT_SHA%', 'dev'],
      ['dev for an empty value', '', 'dev'],
      ['dev without the tag', null, 'dev'],
    ])('starts with %s', async (_case, content, expected) => {
      if (content !== null) {
        const meta = document.createElement('meta')
        meta.name = 'mieru-version'
        meta.content = content
        document.head.append(meta)
      }

      await startedFaro()

      expect(startConfig().app?.version).toBe(expected)
    })
  })

  it('faro: ignores the browser noise Faro recommends, so it never counts as a JS error', async () => {
    await startedFaro()

    expect(startConfig().ignoreErrors).toEqual(
      expect.arrayContaining([
        /^ResizeObserver loop limit exceeded$/,
        /^ResizeObserver loop completed with undelivered notifications$/,
        /^Script error\.$/,
        /chrome-extension:\/\//,
        /moz-extension:\/\//,
      ]),
    )
  })

  it('starts nothing while the collector URL is empty', async () => {
    localStorage.setItem('mieru_faro', 'on')
    const { startFaro } = await loadFaro()

    await startFaro(await testRouter(), '')

    expect(sdk.initializeFaro).not.toHaveBeenCalled()
  })
})

describe('privacy', () => {
  it('privacy: Faro gets no user meta', async () => {
    await startedFaro()

    const config = startConfig()
    expect(config).not.toHaveProperty('user')
    expect(sdk.api.setUser).not.toHaveBeenCalled()
  })

  it('privacy: the web instrumentations leave the console alone', async () => {
    await startedFaro()

    expect(sdk.getWebInstrumentations).toHaveBeenCalledWith(
      expect.objectContaining({ captureConsole: false }),
    )
    expect(startConfig().instrumentations).toContain(WEB_INSTRUMENTATIONS)
  })

  it('privacy: sessions are not persistent', async () => {
    await startedFaro()

    expect(startConfig().sessionTracking).toMatchObject({ persistent: false })
  })

  it('privacy: Faro looks up no geolocation', async () => {
    await startedFaro()

    expect(startConfig().trackGeolocation).toBe(false)
  })

  it('privacy: beforeSend strips the query string from every URL it sends', async () => {
    await startedFaro()
    const { beforeSend } = startConfig()
    if (beforeSend === undefined) throw new Error('initializeFaro got no beforeSend')
    const meta = {
      app: { name: 'mieru-web', environment: 'mieru.example' },
      page: { id: 'page-1', url: 'https://mieru.example/sites/42?period=30d&utm_source=mail' },
    }
    const measurement = {
      type: 'measurement',
      payload: {
        type: 'resource',
        values: { duration: 120 },
        context: {
          name: 'https://mieru.example/api/v1/sites/42/stats/aggregate?period=30d&filters=page',
        },
      },
      meta,
    }
    const exception = {
      type: 'exception',
      payload: {
        type: 'TypeError',
        value: 'x is undefined',
        stacktrace: {
          frames: [{ filename: 'https://mieru.example/assets/index-a1b2.js?v=3', lineno: 1 }],
        },
      },
      meta,
    }

    const sent = JSON.stringify([beforeSend(measurement), beforeSend(exception)])

    expect(sent).not.toContain('?')
    expect(sent).toContain('"https://mieru.example/sites/$siteId"')
    expect(sent).toContain('"https://mieru.example/api/v1/sites/{site_id}/stats/aggregate"')
    expect(sent).toContain('"https://mieru.example/assets/index-a1b2.js"')
    expect(sent).toContain('"measurement"')
    expect(sent).toContain('"x is undefined"')
  })

  it('privacy: the view is the route pattern, never the site id', async () => {
    localStorage.setItem('mieru_faro', 'on')
    const faro = await loadFaro()
    const { renderDashboard } = await import('@/test/dashboard')
    const { router } = renderDashboard('/sites', {
      sites: [makeSite({ id: 42, domain: 'alpha.example' })],
    })
    await faro.startFaro(router, COLLECTOR)

    await router.navigate({ to: '/sites/$siteId', params: { siteId: 42 } })

    await vi.waitFor(() => {
      expect(viewNames()).toContain('/sites/$siteId')
    })
    expect(viewNames().filter((name) => name.includes('42'))).toEqual([])
  })
})

describe('faro reports', () => {
  it('faro: reportError pushes the error once', async () => {
    const faro = await startedFaro()
    const error = new Error('chart exploded')

    faro.reportError(error)

    expect(sdk.api.pushError).toHaveBeenCalledOnce()
    expect(sdk.api.pushError.mock.calls[0]?.[0]).toBe(error)
  })

  it('faro: reportApiError pushes api_error with the route template and the status', async () => {
    const faro = await startedFaro()

    faro.reportApiError({ route: '/api/v1/sites/{site_id}', status: 502 })

    expect(pushedEvents()).toEqual([
      { name: 'api_error', attributes: { route: '/api/v1/sites/{site_id}', status: '502' } },
    ])
  })

  it('faro: reportApiError pushes network as the status of a failed fetch', async () => {
    const faro = await startedFaro()

    faro.reportApiError({ route: '/api/v1/sites', status: 'network' })

    expect(pushedEvents()).toEqual([
      { name: 'api_error', attributes: { route: '/api/v1/sites', status: 'network' } },
    ])
  })

  it('faro: reports before the start are dropped, not queued', async () => {
    localStorage.setItem('mieru_faro', 'on')
    const faro = await loadFaro()

    faro.reportError(new Error('too early'))
    faro.reportApiError({ route: '/api/v1/sites', status: 503 })
    await faro.startFaro(await testRouter(), COLLECTOR)

    expect(sdk.initializeFaro).toHaveBeenCalledOnce()
    expect(sdk.api.pushError).not.toHaveBeenCalled()
    expect(sdk.api.pushEvent).not.toHaveBeenCalled()
  })

  it('faro: a route error pushes one item, the error', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    await startedFaro()
    const { renderApp } = await import('@/test/render')
    // Not a 401 or a 5xx, so the client reports nothing and only the boundary does
    server.use(http.get('/api/v1/me', () => errorResponse(403, 'forbidden', 'Forbidden')))

    renderApp('/sites')

    expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument()
    expect(sdk.api.pushError).toHaveBeenCalledOnce()
    expect(sdk.api.pushError.mock.calls[0]?.[0]).toMatchObject({ status: 403, code: 'forbidden' })
    expect(sdk.api.pushEvent).not.toHaveBeenCalled()
  })

  it('faro: a failed import throws nothing, and a route error still shows its page', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    vi.doMock('@grafana/faro-web-sdk', () => {
      throw new Error('Failed to fetch dynamically imported module')
    })
    localStorage.setItem('mieru_faro', 'on')
    const faro = await loadFaro()

    await expect(faro.startFaro(await testRouter(), COLLECTOR)).resolves.toBeUndefined()
    expect(() => {
      faro.reportError(new Error('after a blocked load'))
      faro.reportApiError({ route: '/api/v1/sites', status: 500 })
    }).not.toThrow()

    const { renderApp } = await import('@/test/render')
    server.use(http.get('/api/v1/me', () => errorResponse(403, 'forbidden', 'Forbidden')))
    renderApp('/sites')

    expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument()
    expect(sdk.initializeFaro).not.toHaveBeenCalled()
  })
})

describe('privacy: what beforeSend sends', () => {
  async function sentThrough(item: unknown): Promise<unknown> {
    await startedFaro()
    const { beforeSend } = startConfig()
    if (beforeSend === undefined) throw new Error('initializeFaro got no beforeSend')
    return beforeSend(item)
  }

  it('privacy: beforeSend turns every site id in a URL into its route template', async () => {
    const meta = {
      app: { name: 'mieru-web', environment: 'mieru.example' },
      page: { id: 'page-1', url: 'https://mieru.example/sites/17907?period=7d' },
      view: { name: '/sites/$siteId' },
    }
    const event = {
      type: 'event',
      payload: {
        name: 'faro.performance.resource',
        attributes: {
          name: 'https://mieru.example/api/v1/sites/17907/stats/breakdown?property=source',
          initiatorType: 'fetch',
        },
      },
      meta,
    }
    const exception = {
      type: 'exception',
      payload: {
        type: 'ApiError',
        value: 'GET /api/v1/sites/17907 failed',
        stacktrace: {
          frames: [
            { filename: 'https://mieru.example/sites/17907', function: 'eval', lineno: 3 },
            { filename: 'https://mieru.example/assets/index-a1b2.js', lineno: 1 },
          ],
        },
      },
      meta,
    }
    const pages = {
      type: 'event',
      payload: {
        name: 'faro.navigation',
        attributes: {
          from: 'https://mieru.example/sites',
          to: 'https://mieru.example/sites/new',
          site: '/sites/17907/settings',
        },
      },
      meta,
    }

    const sent = JSON.stringify([
      await sentThrough(event),
      sdk.initializeFaro.mock.calls[0]?.[0].beforeSend?.(exception),
      sdk.initializeFaro.mock.calls[0]?.[0].beforeSend?.(pages),
    ])

    expect(sent).not.toContain('17907')
    expect(sent).toContain('"https://mieru.example/sites/$siteId"')
    expect(sent).toContain('"https://mieru.example/api/v1/sites/{site_id}/stats/breakdown"')
    expect(sent).toContain('"GET /api/v1/sites/{site_id} failed"')
    expect(sent).toContain('"/sites/$siteId/settings"')
    expect(sent).toContain('"https://mieru.example/sites"')
    expect(sent).toContain('"https://mieru.example/sites/new"')
    expect(sent).toContain('"https://mieru.example/assets/index-a1b2.js"')
    expect(sent).toContain('"lineno":3')
  })

  it('privacy: beforeSend drops the raw user agent and keeps the parsed browser', async () => {
    const browser = { name: 'Chrome', version: '131.0.0.0', os: 'Mac OS 10.15.7', mobile: false }
    const item = {
      type: 'measurement',
      payload: { type: 'web-vitals', values: { lcp: 245 } },
      meta: {
        browser: {
          ...browser,
          userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0',
        },
      },
    }

    const sent = await sentThrough(item)

    expect(sent).toMatchObject({ meta: { browser } })
    expect(sent).not.toHaveProperty('meta.browser.userAgent')
    expect(JSON.stringify(sent)).not.toContain('Mozilla')
  })
})

describe('faro: a failed load never reloads the page', () => {
  beforeEach(() => {
    sessionStorage.clear()
  })

  afterEach(() => {
    sessionStorage.clear()
  })

  // Chrome runs a window's listeners in the order added, capture or not; jsdom runs capture
  // listeners first. Dropping the capture flag gives Chrome's order
  function inChromeListenerOrder() {
    const add = window.addEventListener.bind(window)
    const remove = window.removeEventListener.bind(window)
    vi.spyOn(window, 'addEventListener').mockImplementation((type, listener) => {
      add(type, listener)
    })
    vi.spyOn(window, 'removeEventListener').mockImplementation((type, listener) => {
      remove(type, listener)
    })
  }

  it('faro: a failed Faro import does not reload the page', async () => {
    inChromeListenerOrder()
    const preloadErrors: Event[] = []
    vi.doMock('@grafana/faro-web-sdk', () => {
      // What Vite's preload wrapper does in the build when a dynamic import fails
      const event = new Event('vite:preloadError', { cancelable: true })
      preloadErrors.push(event)
      window.dispatchEvent(event)
      throw new Error('Failed to fetch dynamically imported module')
    })
    localStorage.setItem('mieru_faro', 'on')
    const faro = await loadFaro()
    const { renderApp } = await import('@/test/render')
    const { router } = renderApp('/login')
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()

    await faro.startFaro(router, COLLECTOR)

    expect(preloadErrors).toHaveLength(1)
    expect(preloadErrors[0]?.defaultPrevented).toBe(false)
    expect(sessionStorage.getItem('mieru-chunk-reload')).toBeNull()
    expect(screen.getByRole('heading', { name: 'Log in' })).toBeInTheDocument()
  })

  it('faro: a missing route chunk still reloads the page', async () => {
    inChromeListenerOrder()
    const { renderApp } = await import('@/test/render')
    renderApp('/login')
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument()

    const event = new Event('vite:preloadError', { cancelable: true })
    window.dispatchEvent(event)

    expect(event.defaultPrevented).toBe(true)
    expect(sessionStorage.getItem('mieru-chunk-reload')).toBe('1')
  })
})

describe('faro: the error page starts it', () => {
  beforeEach(() => {
    vi.doMock('@/lib/faro', async (importOriginal) => {
      const actual = await importOriginal<typeof FaroModule>()
      return {
        ...actual,
        startFaro: (router: AnyRouter) => actual.startFaro(router, COLLECTOR),
      }
    })
    vi.stubGlobal('requestIdleCallback', (callback: () => void) => window.setTimeout(callback, 0))
    vi.stubGlobal('cancelIdleCallback', (handle: number) => {
      window.clearTimeout(handle)
    })
    localStorage.setItem('mieru_faro', 'on')
  })

  afterEach(() => {
    // Unmount first: the effects' cleanup cancels their idle callbacks through the stub
    cleanup()
    vi.unstubAllGlobals()
    vi.doUnmock('@/lib/faro')
  })

  it('faro: a route error on a page load starts Faro and pushes the error once', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    server.use(
      http.get('/api/v1/sites/:siteId', () => internalError()),
      meHandler(makeMe()),
      ...sitesHandlers([makeSite({ id: 42, domain: 'alpha.example' })]),
    )
    const { renderApp } = await import('@/test/render')

    renderApp('/sites/42')

    expect(await screen.findByRole('heading', { name: 'Something went wrong' })).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(sdk.api.pushError).toHaveBeenCalledOnce()
    })
    expect(sdk.initializeFaro).toHaveBeenCalledOnce()
    expect(sdk.api.pushError.mock.calls[0]?.[0]).toMatchObject({ status: 500 })
  })
})
