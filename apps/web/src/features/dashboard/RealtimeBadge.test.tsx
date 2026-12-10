import { screen, within } from '@testing-library/react'
import { delay, http } from 'msw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { choosePreset, findCard, lastQuery, renderDashboard } from '@/test/dashboard'
import { internalError } from '@/test/handlers'
import { server } from '@/test/server'

/** The badge's text for `count`: the number, then "current visitor(s)", maybe after a dot. */
function badgePattern(count: number): RegExp {
  return new RegExp(`^\\W*${String(count)} current ${count === 1 ? 'visitor' : 'visitors'}$`)
}

const normalized = (text: string) => text.replace(/\s+/g, ' ').trim()

/** Matches the one element whose whole text reads `pattern`, not its ancestors. */
function reading(pattern: RegExp) {
  return (_content: string, element: Element | null): boolean => {
    const reads = (el: Element) => pattern.test(normalized(el.textContent))
    return element !== null && reads(element) && !Array.from(element.children).some(reads)
  }
}

/** The dashboard's header, where the badge sits next to the domain. */
async function findHeader(domain = 'alpha.example'): Promise<HTMLElement> {
  const heading = await screen.findByRole('heading', { level: 1, name: domain })
  const header = heading.closest('header')
  if (!header) throw new Error('the heading is not inside a header')
  return header
}

function findBadge(header: HTMLElement, count: number): Promise<HTMLElement> {
  return within(header).findByText(reading(badgePattern(count)))
}

function queryAnyBadge(header: HTMLElement): HTMLElement | null {
  return within(header).queryByText(/current visitors?/)
}

function querySkeleton(header: HTMLElement): Element | null {
  return header.querySelector('[data-slot="skeleton"]')
}

/** The cards show the API's numbers: the rest of the page has loaded. */
async function cardsLoaded(): Promise<void> {
  await within(await findCard('visitors')).findByText('845')
}

describe('the realtime badge', () => {
  it('shows the count of current visitors in the header', async () => {
    const { realtimes } = renderDashboard('/sites/1', { realtime: 7 })

    expect(await findBadge(await findHeader(), 7)).toBeInTheDocument()
    expect(realtimes.length).toBeGreaterThan(0)
    expect(realtimes.every((request) => request.siteId === 1)).toBe(true)
  })

  it('says "1 current visitor" in the singular', async () => {
    renderDashboard('/sites/1', { realtime: 1 })

    expect(await findBadge(await findHeader(), 1)).toBeInTheDocument()
  })

  it('says "0 current visitors" when nobody is on the site', async () => {
    renderDashboard('/sites/1', { realtime: 0 })

    expect(await findBadge(await findHeader(), 0)).toBeInTheDocument()
  })

  it('shows a skeleton in the header while the count loads', async () => {
    renderDashboard('/sites/1')
    // The count never arrives; nothing awaited in between, so this answers the first request
    server.use(
      http.get('/api/v1/sites/:siteId/stats/realtime', async () => {
        await delay('infinite')
      }),
    )
    const header = await findHeader()
    await cardsLoaded()

    expect(querySkeleton(header)).not.toBeNull()
    expect(queryAnyBadge(header)).not.toBeInTheDocument()
  })

  it('shows no badge, and no error, when the first load fails', async () => {
    const { realtimes } = renderDashboard('/sites/1', { realtime: () => internalError() })
    const header = await findHeader()
    await cardsLoaded()

    await vi.waitFor(() => {
      expect(realtimes.length).toBeGreaterThan(0)
      expect(querySkeleton(header)).toBeNull()
    })
    expect(queryAnyBadge(header)).not.toBeInTheDocument()
    expect(within(header).queryByRole('button', { name: /retry/i })).not.toBeInTheDocument()
    expect(within(header).queryByText(/couldn.t/i)).not.toBeInTheDocument()
    // The rest of the page keeps working
    expect(within(await findCard('visitors')).getByText('845')).toBeInTheDocument()
  })

  it('asks nothing more on a view change: the count does not depend on the period', async () => {
    const { user, realtimes, aggregates, queryClient } = renderDashboard('/sites/1')
    await findBadge(await findHeader(), 7)
    await cardsLoaded()
    await vi.waitFor(() => {
      expect(queryClient.isFetching({ queryKey: ['realtime', 1] })).toBe(0)
    })
    const before = realtimes.length

    await choosePreset(user, /Last 30 days/, 'Last 7 days')

    await vi.waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe('7d')
      // Every request the view change started has been answered
      expect(queryClient.isFetching()).toBe(0)
    })
    expect(realtimes).toHaveLength(before)
  })
})

describe('the realtime polling', () => {
  beforeEach(() => {
    // Fake time that still moves on by itself, so Testing Library's waits keep working
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-11-15T12:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  /**
   * Renders the dashboard with a count the test can change, waits for the badge to show it,
   * lets a second pass (a refetch on mount settles), and returns the requests made so far.
   */
  async function badgeShowing(
    path: string,
    answer: () => number | ReturnType<typeof internalError>,
  ) {
    const view = renderDashboard(path, { realtime: answer })
    const header = await findHeader()
    await findBadge(header, 7)
    await vi.advanceTimersByTimeAsync(1_000)
    return { ...view, header, before: view.realtimes.length }
  }

  it.each([
    ['the default period', '/sites/1'],
    ['yesterday', '/sites/1?period=yesterday'],
    ['a custom range that ended days ago', '/sites/1?period=custom&from=2026-11-01&to=2026-11-10'],
  ])('asks again after 30 s and shows the new count, for %s', async (_name, path) => {
    let count = 7
    const { header, realtimes, before } = await badgeShowing(path, () => count)
    count = 9

    await vi.advanceTimersByTimeAsync(30_000)

    await vi.waitFor(() => {
      expect(realtimes.length).toBeGreaterThan(before)
    })
    expect(await findBadge(header, 9)).toBeInTheDocument()
  })

  it('waits 30 s between asks, not less', async () => {
    const { realtimes, before } = await badgeShowing('/sites/1', () => 7)

    // 20 s after the first count showed: still no new request
    await vi.advanceTimersByTimeAsync(19_000)
    expect(realtimes).toHaveLength(before)

    await vi.advanceTimersByTimeAsync(11_000)
    await vi.waitFor(() => {
      expect(realtimes.length).toBeGreaterThan(before)
    })
  })

  it('keeps the last count when a poll fails', async () => {
    let fail = false
    const { header, realtimes, before, queryClient } = await badgeShowing('/sites/1', () =>
      fail ? internalError() : 7,
    )
    fail = true

    await vi.advanceTimersByTimeAsync(30_000)

    await vi.waitFor(() => {
      expect(realtimes.length).toBeGreaterThan(before)
      // The failed poll has landed in the cache
      expect(queryClient.getQueryState(['realtime', 1])?.errorUpdateCount).toBeGreaterThan(0)
    })
    expect(await findBadge(header, 7)).toBeInTheDocument()
    expect(querySkeleton(header)).toBeNull()
    expect(within(header).queryByRole('button', { name: /retry/i })).not.toBeInTheDocument()
  })
})
