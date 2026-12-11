import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { makeMe, makeSite, meHandler, sitesHandlers, visitorsHandler } from '@/test/handlers'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'

const ALPHA = makeSite({ id: 1, domain: 'alpha.example' })
const BETA = makeSite({ id: 2, domain: 'beta.example' })

/** The list item or table row that holds the site's link. */
async function rowOf(domain: string): Promise<HTMLElement> {
  const link = await screen.findByRole('link', { name: new RegExp(domain.replace('.', '\\.')) })
  const row = link.closest('li, tr')
  if (!(row instanceof HTMLElement)) throw new Error(`no list item or table row holds ${domain}`)
  return row
}

describe('the sites list', () => {
  it('shows each domain, linked to its dashboard, with its visitors in the last 30 days', async () => {
    server.use(
      meHandler(makeMe()),
      ...sitesHandlers([ALPHA, BETA]),
      visitorsHandler({ 1: 845, 2: 7 }),
    )

    renderApp('/sites')

    const alpha = await rowOf('alpha.example')
    const beta = await rowOf('beta.example')
    expect(within(alpha).getByRole('link', { name: /alpha\.example/ })).toHaveAttribute(
      'href',
      '/sites/1',
    )
    expect(within(beta).getByRole('link', { name: /beta\.example/ })).toHaveAttribute(
      'href',
      '/sites/2',
    )
    expect(await within(alpha).findByText(/\b845\b/)).toBeInTheDocument()
    expect(await within(beta).findByText(/\b7\b/)).toBeInTheDocument()
  })

  it('says "No sites yet" when there are none', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]))

    renderApp('/sites')

    expect(await screen.findByText('No sites yet')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /\.example/ })).not.toBeInTheDocument()
  })

  it('opens /sites/new from "Add a site" in the header', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA]), visitorsHandler({ 1: 845 }))

    const { user, router } = renderApp('/sites')

    // With sites listed there is no empty state: the one link is the header's
    const links = await screen.findAllByRole('link', { name: 'Add a site' })
    expect(links).toHaveLength(1)
    await user.click(links[0] as HTMLElement)

    expect(await screen.findByRole('heading', { level: 1, name: 'Add a site' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sites/new')
    expect(document.title).toBe('Add a site · Mieru')
  })

  it('links "Add a site" in the empty state to /sites/new', async () => {
    server.use(meHandler(makeMe()), ...sitesHandlers([]))

    const { user, router } = renderApp('/sites')

    const emptyState = (await screen.findByText('No sites yet')).parentElement
    if (!emptyState) throw new Error('"No sites yet" has no container')
    const link = within(emptyState).getByRole('link', { name: 'Add a site' })
    expect(link).toHaveAttribute('href', '/sites/new')
    // The header keeps its own link too
    expect(screen.getAllByRole('link', { name: 'Add a site' })).toHaveLength(2)

    await user.click(link)

    expect(await screen.findByRole('heading', { level: 1, name: 'Add a site' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sites/new')
  })

  it('shows a failed count on its own row only, with a retry', async () => {
    // No count for site 1: its stats answer 503
    server.use(meHandler(makeMe()), ...sitesHandlers([ALPHA, BETA]), visitorsHandler({ 2: 7 }))

    const { user } = renderApp('/sites')

    const alpha = await rowOf('alpha.example')
    const beta = await rowOf('beta.example')
    const retry = await within(alpha).findByRole('button', { name: /retry/i })
    expect(await within(beta).findByText(/\b7\b/)).toBeInTheDocument()
    expect(within(beta).queryByRole('button', { name: /retry/i })).not.toBeInTheDocument()

    server.use(visitorsHandler({ 1: 845, 2: 7 }))
    await user.click(retry)

    expect(await within(alpha).findByText(/\b845\b/)).toBeInTheDocument()
  })
})
