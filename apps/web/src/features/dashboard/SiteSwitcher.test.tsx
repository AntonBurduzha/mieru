import { screen, waitFor, within } from '@testing-library/react'
import { delay, http } from 'msw'
import { describe, expect, it } from 'vitest'

import { findCard, renderDashboard } from '@/test/dashboard'
import { makeSite } from '@/test/handlers'
import { server } from '@/test/server'

const SITES = [
  makeSite({ id: 1, domain: 'alpha.example' }),
  makeSite({ id: 2, domain: 'beta.example' }),
  makeSite({ id: 3, domain: 'gamma.example' }),
]

/** Opens the switcher on the dashboard of beta.example and returns its menu. */
async function openSwitcher() {
  const view = renderDashboard('/sites/2', { sites: SITES })
  await screen.findByRole('heading', { level: 1, name: 'beta.example' })
  await view.user.click(await screen.findByRole('button', { name: /switch site|beta\.example/i }))
  const menu = await screen.findByRole('menu')
  return { ...view, menu }
}

/** The link that holds a site's domain in the menu. */
function linkTo(menu: HTMLElement, domain: string): HTMLAnchorElement {
  const link = within(menu).getByText(domain).closest('a')
  if (!link) throw new Error(`no link holds ${domain}`)
  return link
}

/** The current site is marked as such: aria-current on its link, or its item checked. */
function isMarked(link: HTMLElement): boolean {
  const item = link.closest('[role^="menuitem"]') ?? link
  return (
    link.getAttribute('aria-current') === 'page' || item.getAttribute('aria-checked') === 'true'
  )
}

describe('the site switcher', () => {
  it('links every site to its dashboard', async () => {
    const { menu } = await openSwitcher()

    expect(linkTo(menu, 'alpha.example')).toHaveAttribute('href', '/sites/1')
    expect(linkTo(menu, 'beta.example')).toHaveAttribute('href', '/sites/2')
    expect(linkTo(menu, 'gamma.example')).toHaveAttribute('href', '/sites/3')
  })

  it('marks the current site, and only it', async () => {
    const { menu } = await openSwitcher()

    expect(isMarked(linkTo(menu, 'beta.example'))).toBe(true)
    expect(isMarked(linkTo(menu, 'alpha.example'))).toBe(false)
    expect(isMarked(linkTo(menu, 'gamma.example'))).toBe(false)
  })

  it("opens the chosen site's dashboard", async () => {
    const { menu, router, user } = await openSwitcher()

    await user.click(linkTo(menu, 'gamma.example'))

    expect(
      await screen.findByRole('heading', { level: 1, name: 'gamma.example' }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites/3')
    })
  })

  it("never shows the previous site's numbers under the new site's name", async () => {
    const { user } = renderDashboard('/sites/2', { sites: SITES })
    // beta.example's numbers are on screen; the open menu would hide them from queries
    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument()
    // gamma.example's numbers never arrive
    server.use(
      http.get('/api/v1/sites/3/stats/aggregate', async () => {
        await delay('infinite')
      }),
    )
    await user.click(screen.getByRole('button', { name: /switch site|beta\.example/i }))
    const menu = await screen.findByRole('menu')

    await user.click(linkTo(menu, 'gamma.example'))

    expect(
      await screen.findByRole('heading', { level: 1, name: 'gamma.example' }),
    ).toBeInTheDocument()
    expect(within(await findCard('visitors')).queryByText('845')).not.toBeInTheDocument()
  })
})
