import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { components } from '@/api/schema'
import {
  aggregateHandler,
  breakdownHandler,
  createSiteHandler,
  type ErrorBody,
  errorResponse,
  makeMe,
  makeSite,
  makeTotals,
  meHandler,
  realtimeHandler,
  type SiteCreate,
  sitesHandlers,
  timeseriesHandler,
} from '@/test/handlers'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import { containing } from '@/test/text'

const ALPHA = makeSite({ id: 1, domain: 'alpha.example' })
const CREATED = makeSite({ id: 42, domain: 'new.example', timezone: 'Europe/Amsterdam' })

// The zone this test's browser reports: rarely the machine's own, so a form that starts at a
// fixed zone, or at the machine's, fails the preselection test
const BROWSER_ZONE = 'Asia/Tokyo'

beforeEach(() => {
  // The real method, kept before the spy replaces it, and called with each format as `this`
  const realResolve = Object.getOwnPropertyDescriptor(
    Intl.DateTimeFormat.prototype,
    'resolvedOptions',
  )?.value as (this: Intl.DateTimeFormat) => Intl.ResolvedDateTimeFormatOptions
  const machineZone = realResolve.call(new Intl.DateTimeFormat()).timeZone
  // Only a format made without an explicit zone gets the browser's zone
  vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockImplementation(function (
    this: Intl.DateTimeFormat,
  ) {
    const options = realResolve.call(this)
    return options.timeZone === machineZone ? { ...options, timeZone: BROWSER_ZONE } : options
  })
})

/** The new site's page: its stats (for the dashboard) and its install check, both handled. */
function sitePageHandlers() {
  const installCheck: components['schemas']['InstallCheck'] = { installed: false }
  return [
    aggregateHandler(makeTotals()),
    timeseriesHandler([]),
    realtimeHandler(0),
    breakdownHandler([]),
    http.get('/api/v1/sites/:siteId/verify', () => HttpResponse.json(installCheck)),
  ]
}

/** A verified user on `/sites/new`, with POST /sites answering `answer`. */
function openForm(answer: () => HttpResponse<ErrorBody>, bodies: SiteCreate[] = []) {
  server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA]), createSiteHandler(answer, bodies))
  return renderApp('/sites/new')
}

async function submitDomain(user: ReturnType<typeof renderApp>['user'], domain: string) {
  await user.type(await screen.findByLabelText('Domain'), domain)
  await user.click(screen.getByRole('button', { name: 'Add site' }))
}

describe('adding a site', () => {
  it('posts the domain and timezone, toasts "Site added" and opens the site\'s page', async () => {
    const bodies: SiteCreate[] = []
    server.use(
      meHandler(makeMe()),
      ...sitesHandlers([ALPHA, CREATED]),
      createSiteHandler(CREATED, bodies),
      ...sitePageHandlers(),
    )

    const { user, router } = renderApp('/sites/new')
    await user.type(await screen.findByLabelText('Domain'), 'new.example')
    await user.selectOptions(screen.getByLabelText('Timezone'), 'Europe/Amsterdam')
    await user.click(screen.getByRole('button', { name: 'Add site' }))

    expect(await screen.findByText('Site added')).toBeInTheDocument()
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites/42')
    })
    expect(bodies).toEqual([{ domain: 'new.example', timezone: 'Europe/Amsterdam' }])
    await waitFor(() => {
      expect(document.title).toBe('new.example · Mieru')
    })
  })

  it('adds the new site to the cached list, so "/" then opens the list of both', async () => {
    // The server's list gains the site once it is posted
    const sites = [ALPHA]
    server.use(
      meHandler(makeMe()),
      ...sitesHandlers(sites),
      http.post('/api/v1/sites', () => {
        sites.push(CREATED)
        return HttpResponse.json(CREATED, { status: 201 })
      }),
      ...sitePageHandlers(),
    )

    const { user, router } = renderApp('/sites')
    await user.click(await screen.findByRole('link', { name: 'Add a site' }))
    await submitDomain(user, 'new.example')
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites/42')
    })
    await user.click(screen.getByRole('link', { name: 'Mieru' }))

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites')
    })
    expect(await screen.findByRole('link', { name: containing('alpha.example') })).toBeVisible()
    expect(screen.getByRole('link', { name: containing('new.example') })).toBeVisible()
  })

  it("starts the timezone at the browser's zone, and offers UTC", async () => {
    openForm(() => errorResponse(500, 'internal_error', 'Internal server error'))

    const timezone = await screen.findByLabelText('Timezone')

    expect(timezone).toHaveValue(BROWSER_ZONE)
    expect(screen.getByRole('option', { name: 'UTC' })).toBeInTheDocument()
    expect(screen.getByLabelText('Domain')).toHaveAttribute('placeholder', 'example.com')
  })

  it('says "Enter a domain" for an empty domain, and sends nothing', async () => {
    const bodies: SiteCreate[] = []
    const { user } = openForm(
      () => errorResponse(500, 'internal_error', 'Internal server error'),
      bodies,
    )

    await user.click(await screen.findByRole('button', { name: 'Add site' }))

    const domain = screen.getByLabelText('Domain')
    await waitFor(() => {
      expect(domain).toHaveAccessibleDescription(containing('Enter a domain'))
    })
    expect(domain).toHaveAttribute('aria-invalid', 'true')
    expect(bodies).toEqual([])
  })

  it.each([
    [422, 'invalid_domain', 'Enter a domain such as example.com, without a port or a path'],
    [409, 'conflict', 'new.example is registered already'],
  ])('puts a %i %s under Domain with its message', async (status, code, message) => {
    const { user, router } = openForm(() => errorResponse(status, code, message))

    await submitDomain(user, 'new.example')

    const domain = screen.getByLabelText('Domain')
    await waitFor(() => {
      expect(domain).toHaveAccessibleDescription(containing(message))
    })
    expect(domain).toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sites/new')
  })

  it('shows any other error at the top of the form', async () => {
    const { user, router } = openForm(() =>
      errorResponse(500, 'internal_error', 'Internal server error'),
    )

    await submitDomain(user, 'new.example')

    expect(await screen.findByRole('alert')).toHaveTextContent('Internal server error')
    expect(screen.getByLabelText('Domain')).not.toHaveAttribute('aria-invalid', 'true')
    expect(screen.queryByText('Site added')).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sites/new')
  })
})

describe('/sites/new for an unverified user', () => {
  it('says "Verify your email to add a site" and shows no form', async () => {
    server.use(meHandler(makeMe({ email_verified: false })), ...sitesHandlers([]))

    renderApp('/sites/new')

    expect(await screen.findByText('Verify your email to add a site')).toBeInTheDocument()
    expect(screen.queryByLabelText('Domain')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add site' })).not.toBeInTheDocument()
  })
})
