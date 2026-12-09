import { screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { findCard, renderDashboard } from '@/test/dashboard'
import { makeSite } from '@/test/handlers'

import { pollInterval } from './queries'
import { dashboardSearch, statsParams } from './search'

/** The stats parameters of a dashboard URL's search. */
function paramsOf(search: Record<string, string>) {
  return statsParams(dashboardSearch.parse(search))
}

describe('pollInterval', () => {
  const TODAY = '2026-11-16'

  it.each(['today', '7d', '30d', 'month', '12mo'])(
    'polls every 60 s for %s, which includes today',
    (period) => {
      expect(pollInterval(paramsOf({ period }), TODAY)).toBe(60_000)
    },
  )

  it('never polls yesterday', () => {
    expect(pollInterval(paramsOf({ period: 'yesterday' }), TODAY)).toBe(false)
  })

  it('polls a custom range that ends today', () => {
    const params = paramsOf({ period: 'custom', from: '2026-11-01', to: '2026-11-16' })

    expect(pollInterval(params, TODAY)).toBe(60_000)
  })

  it('polls a custom range that ends after today', () => {
    const params = paramsOf({ period: 'custom', from: '2026-11-01', to: '2026-11-20' })

    expect(pollInterval(params, TODAY)).toBe(60_000)
  })

  it('never polls a custom range that ended yesterday', () => {
    const params = paramsOf({ period: 'custom', from: '2026-11-01', to: '2026-11-15' })

    expect(pollInterval(params, TODAY)).toBe(false)
  })

  it('polls with filters too', () => {
    expect(pollInterval(paramsOf({ period: '7d', source: 'Google' }), TODAY)).toBe(60_000)
  })
})

describe('the dashboard polling', () => {
  // 20:00 UTC on the 15th: the browser (UTC-12 to UTC+3) is still on the 15th, while the
  // site, in UTC+14, is already on the 16th
  const KIRITIMATI = makeSite({ id: 1, domain: 'alpha.example', timezone: 'Pacific/Kiritimati' })

  beforeEach(() => {
    // Fake time that still moves on by itself, so Testing Library's waits keep working
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-11-15T20:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  /** Renders the dashboard, waits for its first stats, then lets 61 seconds pass. */
  async function afterAMinute(path: string) {
    const view = renderDashboard(path, { sites: [KIRITIMATI] })
    await screen.findByRole('heading', { level: 1, name: 'alpha.example' })
    // The first answers are in: the card shows the API's number
    await within(await findCard('visitors')).findByText('845')
    await vi.waitFor(() => {
      expect(view.aggregates.length).toBeGreaterThan(0)
      expect(view.timeseries.length).toBeGreaterThan(0)
    })
    const before = { aggregates: view.aggregates.length, timeseries: view.timeseries.length }
    await vi.advanceTimersByTimeAsync(61_000)
    return { ...view, before }
  }

  it('asks for the stats again after 60 s while the period includes today', async () => {
    const { aggregates, timeseries, before } = await afterAMinute('/sites/1')

    await vi.waitFor(() => {
      expect(aggregates.length).toBeGreaterThan(before.aggregates)
      expect(timeseries.length).toBeGreaterThan(before.timeseries)
    })
  })

  it('asks for nothing more on yesterday', async () => {
    const { aggregates, timeseries, before } = await afterAMinute('/sites/1?period=yesterday')

    expect(aggregates).toHaveLength(before.aggregates)
    expect(timeseries).toHaveLength(before.timeseries)
  })

  it("polls a custom range that ends on the site's today", async () => {
    const { aggregates, before } = await afterAMinute(
      '/sites/1?period=custom&from=2026-11-10&to=2026-11-16',
    )

    await vi.waitFor(() => {
      expect(aggregates.length).toBeGreaterThan(before.aggregates)
    })
  })

  it("never polls a custom range that ends on the browser's today, the site's yesterday", async () => {
    const { aggregates, timeseries, before } = await afterAMinute(
      '/sites/1?period=custom&from=2026-11-10&to=2026-11-15',
    )

    expect(aggregates).toHaveLength(before.aggregates)
    expect(timeseries).toHaveLength(before.timeseries)
  })
})
