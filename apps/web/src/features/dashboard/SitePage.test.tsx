import { screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { choosePreset, findCard, lastQuery, renderDashboard } from '@/test/dashboard'

/** The guide's heading, shown instead of the dashboard on a site without events. */
const GUIDE = { level: 2, name: 'Install the snippet' } as const

/** The cards show the API's numbers: the dashboard has loaded. */
async function cardsLoaded(): Promise<void> {
  await within(await findCard('visitors')).findByText('845')
}

describe("the site page's choice between the guide and the dashboard", () => {
  it('shows the dashboard and no guide when verify answers true', async () => {
    const { verifies, queryClient } = renderDashboard('/sites/1', { installed: true })

    await cardsLoaded()
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0)
    })

    expect(verifies).toEqual([1])
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Copy snippet' })).not.toBeInTheDocument()
  })

  it('shows the dashboard and no guide when verify fails with 503', async () => {
    const { verifies, queryClient } = renderDashboard('/sites/1', { installed: 503 })

    await cardsLoaded()
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0)
    })

    expect(verifies.length).toBeGreaterThan(0)
    expect(verifies.every((siteId) => siteId === 1)).toBe(true)
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument()
    expect(screen.queryByText(/Waiting for the first event/)).not.toBeInTheDocument()
  })

  it('shows the guide, and no dashboard, when verify answers false', async () => {
    const { verifies, aggregates, timeseries, realtimes, breakdowns, queryClient } =
      renderDashboard('/sites/1', { installed: false })

    expect(await screen.findByRole('heading', GUIDE)).toBeInTheDocument()
    await vi.waitFor(() => {
      expect(queryClient.isFetching({ queryKey: ['sites', 1, 'verify'] })).toBe(0)
    })

    expect(verifies.length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /Unique visitors/ })).not.toBeInTheDocument()
    // No stats are asked for a site that has none
    expect(aggregates).toHaveLength(0)
    expect(timeseries).toHaveLength(0)
    expect(realtimes).toHaveLength(0)
    expect(breakdowns).toHaveLength(0)
  })

  it('asks verify no more after a period change', async () => {
    const { user, verifies, aggregates, queryClient } = renderDashboard('/sites/1')
    await cardsLoaded()
    await vi.waitFor(() => {
      expect(queryClient.isFetching()).toBe(0)
    })
    expect(verifies).toHaveLength(1)

    await choosePreset(user, /Last 30 days/, 'Last 7 days')

    await vi.waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe('7d')
      // Every request the view change started has been answered
      expect(queryClient.isFetching()).toBe(0)
    })
    expect(verifies).toHaveLength(1)
  })
})

describe('"Open the dashboard" after the check turns green', () => {
  beforeEach(() => {
    // Fake time that still moves on by itself, so Testing Library's waits keep working
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-11-15T12:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('shows the dashboard in place of the guide', async () => {
    let installed = false
    const { user, aggregates } = renderDashboard('/sites/1', { installed: () => installed })
    expect(await screen.findByRole('heading', GUIDE)).toBeInTheDocument()
    installed = true

    await vi.advanceTimersByTimeAsync(5_500)
    const open = await screen.findByRole('button', { name: 'Open the dashboard' })
    // Green alone doesn't swap the page: the user chooses when
    expect(screen.getByRole('heading', GUIDE)).toBeInTheDocument()

    await user.click(open)

    await cardsLoaded()
    expect(aggregates.length).toBeGreaterThan(0)
    expect(screen.queryByRole('heading', GUIDE)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Open the dashboard' })).not.toBeInTheDocument()
  })
})
