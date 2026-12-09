import { screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { choosePreset, findOption, lastQuery, renderDashboard, searchOf } from '@/test/dashboard'
import { makeSite } from '@/test/handlers'

describe('the date picker', () => {
  it('shows the current period on its button', async () => {
    renderDashboard('/sites/1?period=7d')

    expect(await screen.findByRole('button', { name: /Last 7 days/ })).toBeInTheDocument()
  })

  it.each([
    ['Today', 'today'],
    ['Yesterday', 'yesterday'],
    ['Last 7 days', '7d'],
    ['This month', 'month'],
    ['Last 12 months', '12mo'],
  ])('"%s" writes period=%s, and the stats follow', async (preset, period) => {
    const { router, user, aggregates, timeseries } = renderDashboard('/sites/1')

    await choosePreset(user, /Last 30 days/, preset)

    await waitFor(() => {
      expect(searchOf(router).get('period')).toBe(period)
    })
    await waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe(period)
      expect(lastQuery(timeseries).get('period')).toBe(period)
    })
  })

  it('"Last 30 days", the default, leaves period out of the URL', async () => {
    const { router, user, aggregates } = renderDashboard('/sites/1?period=7d')

    await choosePreset(user, /Last 7 days/, 'Last 30 days')

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/sites/1')
      expect(searchOf(router).has('period')).toBe(false)
    })
    await waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe('30d')
    })
  })

  it('keeps the filters and the chart metric when the period changes', async () => {
    const { router, user } = renderDashboard('/sites/1?metric=pageviews&source=Google')

    await choosePreset(user, /Last 30 days/, 'Last 7 days')

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({
        period: '7d',
        metric: 'pageviews',
        source: 'Google',
      })
    })
  })

  describe('the custom range', () => {
    // 20:00 UTC on the 15th: the browser (UTC-12 to UTC+3) is still on the 15th, while the
    // site, in UTC+14, is already on the 16th
    const SITE = makeSite({ id: 1, domain: 'alpha.example', timezone: 'Pacific/Kiritimati' })

    afterEach(() => {
      vi.useRealTimers()
    })

    /** The dashboard on the 15th (UTC), with the custom range's calendar open. */
    async function openCalendar(path: string) {
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date('2026-11-15T20:00:00Z'))
      const view = renderDashboard(path, { sites: [SITE] })
      await view.user.click(await screen.findByRole('button', { name: /Today/ }))
      await view.user.click(await findOption('Custom range…'))
      // The calendar comes in its own chunk, loaded as the popover opens
      await screen.findByRole('grid')
      return view
    }

    /** A day of November 2026 in the calendar, by its full date ("November 3rd, 2026"). */
    function day(date: number): HTMLElement {
      return screen.getByRole('button', {
        name: new RegExp(`November ${date}(st|nd|rd|th)?, 2026`),
      })
    }

    it("offers days up to the site's today, never after it", async () => {
      await openCalendar('/sites/1?period=today')

      // The browser is still on the 15th; the site is on the 16th
      expect(day(16)).toBeEnabled()
      expect(day(17)).toBeDisabled()
      expect(day(30)).toBeDisabled()
    })

    it('gives the focus back to the picker after Apply', async () => {
      const { user } = await openCalendar('/sites/1?period=today')

      await user.click(day(3))
      await user.click(day(10))
      await user.click(screen.getByRole('button', { name: /^apply$/i }))

      await waitFor(() => {
        expect(screen.queryByRole('grid')).not.toBeInTheDocument()
      })
      expect(screen.getByRole('button', { name: /Nov 3/ })).toHaveFocus()
    })

    it('writes period=custom with from and to, and the stats follow', async () => {
      const { router, user, aggregates } = await openCalendar('/sites/1?period=today')

      await user.click(day(3))
      await user.click(day(10))
      // An "Apply" button, if the picker has one, writes the range
      const apply = screen.queryByRole('button', { name: /^apply$/i })
      if (apply) await user.click(apply)

      await waitFor(() => {
        expect(Object.fromEntries(searchOf(router))).toEqual({
          period: 'custom',
          from: '2026-11-03',
          to: '2026-11-10',
        })
      })
      await waitFor(() => {
        const query = lastQuery(aggregates)
        expect(query.get('period')).toBe('custom')
        expect(query.get('from')).toBe('2026-11-03')
        expect(query.get('to')).toBe('2026-11-10')
      })
    })
  })
})
