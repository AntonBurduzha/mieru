import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { countryName } from '@/lib/format'
import { BREAKDOWN_ROWS, renderDashboard, searchOf } from '@/test/dashboard'
import type { BreakdownItem, StatsRequest } from '@/test/handlers'

/** A panel: a section named by its name. */
function findPanel(name: string): Promise<HTMLElement> {
  return screen.findByRole('region', { name })
}

/** The row buttons inside `container` (a panel or the dialog), in the order they show. */
function rowButtons(container: HTMLElement): HTMLElement[] {
  return within(container).queryAllByRole('button', { name: /^Add filter: / })
}

function showMore(panel: HTMLElement): HTMLElement | null {
  return within(panel).queryByRole('button', { name: 'Show more' })
}

/** `n` values `<prefix>-001`, `<prefix>-002`…, most first. */
function many(prefix: string, n: number): BreakdownItem[] {
  return Array.from({ length: n }, (_item, index) => ({
    value: `${prefix}-${String(index + 1).padStart(3, '0')}`,
    count: 10_000 - index,
  }))
}

/** The requests for `property` that asked for 100 rows: the dialog's. */
function dialogRequests(breakdowns: StatsRequest[], property: string): StatsRequest[] {
  return breakdowns.filter(
    (request) => request.query.get('property') === property && request.query.get('limit') === '100',
  )
}

/** Clicks the panel's "Show more" and returns the dialog it opens, named `title`. */
async function openDialog(
  user: ReturnType<typeof renderDashboard>['user'],
  panel: HTMLElement,
  title: string,
): Promise<HTMLElement> {
  await user.click(await within(panel).findByRole('button', { name: 'Show more' }))
  return screen.findByRole('dialog', { name: title })
}

describe('show more', () => {
  it('shows "Show more" only on a tab whose first page has a next page', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) => {
        // Exactly 10 rows: one full page, no next one
        if (property === 'source') return many('src', 10)
        if (property === 'utm_campaign') return many('camp', 11)
        if (property === 'page') return many('/p', 11)
        return BREAKDOWN_ROWS[property]
      },
    })

    const pages = await findPanel('Pages')
    expect(await within(pages).findByRole('button', { name: 'Show more' })).toBeVisible()

    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is src-001' })
    expect(rowButtons(sources)).toHaveLength(10)
    expect(showMore(sources)).toBeNull()
    for (const name of ['Countries', 'Devices']) {
      const panel = await findPanel(name)
      expect(await within(panel).findAllByRole('button', { name: /^Add filter: / })).not.toEqual([])
      expect(showMore(panel)).toBeNull()
    }

    await user.click(within(sources).getByRole('tab', { name: 'UTM campaigns' }))

    expect(await within(sources).findByRole('button', { name: 'Show more' })).toBeVisible()
    expect(rowButtons(sources)).toHaveLength(10)
  })

  it("opens a dialog titled by the tab's label with the first 100 rows, asked from page 1", async () => {
    const { user, breakdowns } = renderDashboard('/sites/1?period=7d&device=Desktop', {
      breakdown: (property) =>
        property === 'utm_campaign' ? many('camp', 150) : BREAKDOWN_ROWS[property],
    })
    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })
    await user.click(within(sources).getByRole('tab', { name: 'UTM campaigns' }))

    const dialog = await openDialog(user, sources, 'UTM campaigns')

    await within(dialog).findByRole('button', { name: 'Add filter: UTM campaign is camp-001' })
    const rows = rowButtons(dialog)
    expect(rows).toHaveLength(100)
    expect(rows.at(-1)).toHaveAccessibleName('Add filter: UTM campaign is camp-100')
    const [asked, ...more] = dialogRequests(breakdowns, 'utm_campaign')
    expect(more).toEqual([])
    expect(asked?.siteId).toBe(1)
    expect([...(asked?.query.keys() ?? [])].sort()).toEqual([
      'filters',
      'limit',
      'page',
      'period',
      'property',
    ])
    expect(asked?.query.get('page')).toBe('1')
    expect(asked?.query.get('period')).toBe('7d')
    expect(asked?.query.get('filters')).toBe('device==Desktop')
  })

  it('"Load more" asks for the next page while there is one, then goes', async () => {
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'page' ? many('/p', 250) : BREAKDOWN_ROWS[property]),
    })
    const pages = await findPanel('Pages')
    const dialog = await openDialog(user, pages, 'Pages')
    await within(dialog).findByRole('button', { name: 'Add filter: Page is /p-001' })
    expect(rowButtons(dialog)).toHaveLength(100)

    await user.click(within(dialog).getByRole('button', { name: 'Load more' }))

    await within(dialog).findByRole('button', { name: 'Add filter: Page is /p-200' })
    expect(rowButtons(dialog)).toHaveLength(200)
    expect(rowButtons(dialog)[100]).toHaveAccessibleName('Add filter: Page is /p-101')

    await user.click(within(dialog).getByRole('button', { name: 'Load more' }))

    await within(dialog).findByRole('button', { name: 'Add filter: Page is /p-250' })
    expect(rowButtons(dialog)).toHaveLength(250)
    expect(within(dialog).queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    expect(dialogRequests(breakdowns, 'page').map((request) => request.query.get('page'))).toEqual([
      '1',
      '2',
      '3',
    ])
  })

  it('shows no "Load more" when the first page holds every row', async () => {
    const codes = ['NL', 'DE', 'US', 'UA', 'FR', 'GB', 'PL', 'ES', 'IT', 'SE', 'NO', 'FI']
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'country'
          ? codes.map((value, index) => ({ value, count: 500 - index }))
          : BREAKDOWN_ROWS[property],
    })
    const countries = await findPanel('Countries')

    const dialog = await openDialog(user, countries, 'Countries')

    await within(dialog).findByRole('button', {
      name: `Add filter: Country is ${countryName('FI')}`,
    })
    expect(rowButtons(dialog)).toHaveLength(12)
    expect(within(dialog).queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    expect(dialogRequests(breakdowns, 'country')).toHaveLength(1)
  })

  it("a dialog row adds its filter, closes the dialog and focuses the panel's active tab", async () => {
    const { router, user } = renderDashboard('/sites/1?period=7d', {
      // Filtered, the list is short: "Show more" goes, so focus can't go back to it
      breakdown: (property, query) =>
        property === 'utm_source' && !query.has('filters')
          ? many('src', 150)
          : BREAKDOWN_ROWS[property],
    })
    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })
    const tab = within(sources).getByRole('tab', { name: 'UTM sources' })
    await user.click(tab)
    const dialog = await openDialog(user, sources, 'UTM sources')

    await user.click(
      await within(dialog).findByRole('button', { name: 'Add filter: UTM source is src-042' }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({
        period: '7d',
        utm_source: 'src-042',
      })
    })
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    expect(
      await screen.findByRole('button', { name: 'Remove filter: UTM source is src-042' }),
    ).toBeInTheDocument()
    await within(sources).findByRole('button', { name: 'Add filter: UTM source is newsletter' })
    expect(showMore(sources)).toBeNull()
    expect(tab).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => {
      expect(tab).toHaveFocus()
    })
  })

  it('a dialog row on Countries focuses its heading', async () => {
    const codes = ['NL', 'DE', 'US', 'UA', 'FR', 'GB', 'PL', 'ES', 'IT', 'SE', 'NO', 'FI']
    const { router, user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'country'
          ? codes.map((value, index) => ({ value, count: 500 - index }))
          : BREAKDOWN_ROWS[property],
    })
    const countries = await findPanel('Countries')
    const heading = within(countries).getByRole('heading', { level: 2, name: 'Countries' })
    const dialog = await openDialog(user, countries, 'Countries')

    await user.click(
      await within(dialog).findByRole('button', {
        name: `Add filter: Country is ${countryName('FR')}`,
      }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ country: 'FR' })
    })
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    await waitFor(() => {
      expect(heading).toHaveFocus()
    })
  })

  it('Escape closes the dialog, adds no filter and gives focus back to "Show more"', async () => {
    const { router, user } = renderDashboard('/sites/1?period=7d', {
      breakdown: (property) => (property === 'device' ? many('dev', 30) : BREAKDOWN_ROWS[property]),
    })
    const devices = await findPanel('Devices')
    const button = await within(devices).findByRole('button', { name: 'Show more' })
    const dialog = await openDialog(user, devices, 'Devices')
    await within(dialog).findByRole('button', { name: 'Add filter: Device is dev-030' })

    await user.keyboard('{Escape}')

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })
    expect(button).toHaveFocus()
    expect(Object.fromEntries(searchOf(router))).toEqual({ period: '7d' })
  })
})
