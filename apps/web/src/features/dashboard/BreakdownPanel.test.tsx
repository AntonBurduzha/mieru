import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { countryName, formatCompact, formatNumber } from '@/lib/format'
import {
  BREAKDOWN_ROWS,
  choosePreset,
  findCard,
  lastQuery,
  renderDashboard,
  searchOf,
} from '@/test/dashboard'
import {
  type BreakdownItem,
  internalError,
  type StatsRequest,
  statsUnavailable,
} from '@/test/handlers'

/** The four panels, each with its tabs' labels in order (the spec's `PANELS`). */
const PANEL_TABS = {
  Sources: ['Sources', 'UTM sources', 'UTM mediums', 'UTM campaigns'],
  Pages: ['Pages', 'Entry pages', 'Exit pages'],
  Devices: ['Devices', 'Browsers', 'OS'],
} as const

/** The property each panel's first tab breaks down by. */
const FIRST_TABS = ['source', 'page', 'country', 'device']

/** A panel: a section named by its name. */
function findPanel(name: string): Promise<HTMLElement> {
  return screen.findByRole('region', { name })
}

/** The row buttons of a panel, in the order they show. */
function rowButtons(panel: HTMLElement): HTMLElement[] {
  return within(panel).queryAllByRole('button', { name: /^Add filter: / })
}

/** The panel shows exactly these rows (`Source is Google`), in this order. */
function expectRows(panel: HTMLElement, labels: string[]): void {
  const expected = labels.map((label) =>
    within(panel).getByRole('button', { name: `Add filter: ${label}` }),
  )
  expect(rowButtons(panel).map((button) => expected.indexOf(button))).toEqual(
    labels.map((_label, index) => index),
  )
}

/** A description that holds `count` as a word of its own: "480", not "4800". */
function holding(count: string): RegExp {
  const escaped = count.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(`(^|\\s)${escaped}(\\s|$)`)
}

function querySkeleton(panel: HTMLElement): Element | null {
  return panel.querySelector('[data-slot="skeleton"]')
}

/** The panel, or something inside it, says it is busy. */
function isBusy(panel: HTMLElement): boolean {
  return (
    panel.getAttribute('aria-busy') === 'true' || panel.querySelector('[aria-busy="true"]') !== null
  )
}

/** The one element inside the row whose width is set inline: the bar, as a percent. */
function barWidth(button: HTMLElement): number {
  const row = button.closest('li')
  if (!row) throw new Error('the row is not a list item')
  const bars = Array.from(row.querySelectorAll<HTMLElement>('[style]')).filter(
    (el) => el.style.width !== '',
  )
  expect(bars).toHaveLength(1)
  const width = (bars[0] as HTMLElement).style.width
  expect(width).toMatch(/%$/)
  return Number.parseFloat(width)
}

/** Each panel's first tab shows its first default row: the page has loaded. */
async function panelsLoaded(): Promise<void> {
  const firsts: [string, string][] = [
    ['Sources', 'Source is Google'],
    ['Pages', 'Page is /'],
    ['Countries', `Country is ${countryName('NL')}`],
    ['Devices', 'Device is Desktop'],
  ]
  for (const [panel, label] of firsts) {
    await within(await findPanel(panel)).findByRole('button', { name: `Add filter: ${label}` })
  }
}

function propertiesOf(requests: StatsRequest[]): string[] {
  return [...new Set(requests.map((request) => request.query.get('property') ?? ''))].sort()
}

/** A promise the test opens when it chooses: an answer held back until then. */
function gate() {
  let release: (() => void) | undefined
  const opened = new Promise<void>((resolve) => {
    release = resolve
  })
  return {
    opened,
    open: () => {
      release?.()
    },
  }
}

// A flag is a pair of regional-indicator symbols, one per letter of the country code
const FLAGS = { NL: '\u{1F1F3}\u{1F1F1}', DE: '\u{1F1E9}\u{1F1EA}' } as const
const ANY_FLAG = /[\u{1F1E6}-\u{1F1FF}]/u

/** The list item a row's button sits in. */
function rowOf(button: HTMLElement): HTMLElement {
  const row = button.closest('li')
  if (!row) throw new Error('the row is not a list item')
  return row
}

/** The elements inside `row` whose own text nodes hold `text`. */
function holdersOf(row: HTMLElement, text: string): Element[] {
  return Array.from(row.querySelectorAll('*')).filter((element) =>
    Array.from(element.childNodes).some(
      (node) => node.nodeType === Node.TEXT_NODE && (node.textContent ?? '').includes(text),
    ),
  )
}

/** The row's flag sits in one element of its own, hidden from assistive tech, inside the row. */
function expectHiddenFlag(row: HTMLElement, flag: string): void {
  const holders = holdersOf(row, flag)
  expect(holders).toHaveLength(1)
  const hidden = (holders[0] as Element).closest('[aria-hidden="true"]')
  expect(hidden).not.toBeNull()
  expect(row.contains(hidden)).toBe(true)
}

describe('rows', () => {
  it('shows the four panels, Sources, Pages and Devices with their tabs, the first selected', async () => {
    renderDashboard('/sites/1')

    expect(await findPanel('Countries')).toBeInTheDocument()
    for (const [name, labels] of Object.entries(PANEL_TABS)) {
      const panel = await findPanel(name)
      const tabs = within(panel).getAllByRole('tab')
      expect(tabs.map((tab) => tab.textContent.trim())).toEqual(labels)
      expect(within(panel).getByRole('tab', { name: labels[0] })).toHaveAttribute(
        'aria-selected',
        'true',
      )
      for (const label of labels.slice(1)) {
        expect(within(panel).getByRole('tab', { name: label })).toHaveAttribute(
          'aria-selected',
          'false',
        )
      }
    }
  })

  it('shows Countries, its one tab, as a heading with no tabs', async () => {
    renderDashboard('/sites/1')

    const countries = await findPanel('Countries')
    expect(within(countries).getByRole('heading', { level: 2, name: 'Countries' })).toBeVisible()
    expect(within(countries).queryByRole('tablist')).not.toBeInTheDocument()
    expect(within(countries).queryByRole('tab')).not.toBeInTheDocument()
  })

  it("shows a tab's values in the API's order, 10 at most", async () => {
    const many: BreakdownItem[] = Array.from({ length: 15 }, (_item, index) => ({
      value: `site-${String(index + 1).padStart(2, '0')}.example`,
      count: 300 - index * 10,
    }))
    renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'source' ? many : BREAKDOWN_ROWS[property]),
    })

    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is site-01.example' })

    expectRows(
      sources,
      many.slice(0, 10).map(({ value }) => `Source is ${value}`),
    )
    expect(
      within(sources).queryByRole('button', { name: 'Add filter: Source is site-11.example' }),
    ).not.toBeInTheDocument()
  })

  it('shows each row with its value, and its count compact with the exact one in title', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Google', count: 12_345 },
              { value: 'Direct', count: 980 },
            ]
          : BREAKDOWN_ROWS[property],
    })

    const sources = await findPanel('Sources')
    const google = await within(sources).findByRole('button', {
      name: 'Add filter: Source is Google',
    })
    const row = google.closest('li')
    if (!row) throw new Error('the row is not a list item')

    expect(within(row).getByText('Google')).toBeInTheDocument()
    const count = within(row).getByText(formatCompact(12_345))
    expect(count).toHaveAttribute('title', formatNumber(12_345))
    expect(count.textContent).not.toBe(formatNumber(12_345))
    expect(google).toHaveAccessibleDescription(holding(formatCompact(12_345)))
    const direct = within(sources).getByRole('button', { name: 'Add filter: Source is Direct' })
    expect(direct).toHaveAccessibleDescription(holding('980'))
  })

  it('sizes each bar against the largest row', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Google', count: 400 },
              { value: 'Direct', count: 200 },
              { value: 'news.example', count: 100 },
            ]
          : BREAKDOWN_ROWS[property],
    })

    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })

    const widths = rowButtons(sources).map(barWidth)
    expect(widths).toHaveLength(3)
    expect(widths[0]).toBeCloseTo(100)
    expect(widths[1]).toBeCloseTo(50)
    expect(widths[2]).toBeCloseTo(25)
  })

  it('names the property and its metric in the column headers: Visits for entry pages', async () => {
    const { user } = renderDashboard('/sites/1')

    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })
    expect(within(sources).getByText('Source', { exact: true })).toBeInTheDocument()
    expect(within(sources).getByText('Visitors', { exact: true })).toBeInTheDocument()

    const pages = await findPanel('Pages')
    await user.click(within(pages).getByRole('tab', { name: 'Entry pages' }))

    // The API answers entry pages with visits; the panel reads that metric
    const home = await within(pages).findByRole('button', { name: 'Add filter: Entry page is /' })
    expect(home).toHaveAccessibleDescription(holding('480'))
    expect(within(pages).getByText('Entry page', { exact: true })).toBeInTheDocument()
    expect(within(pages).getByText('Visits', { exact: true })).toBeInTheDocument()
    expect(within(pages).queryByText('Visitors', { exact: true })).not.toBeInTheDocument()
  })

  it('renders a value from visitors as text, never as HTML', async () => {
    const value = '/<img src=x onerror="alert(1)">'
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'page' ? [{ value, count: 40 }] : BREAKDOWN_ROWS[property],
    })

    const pages = await findPanel('Pages')
    const row = await within(pages).findByRole('button', { name: `Add filter: Page is ${value}` })

    expect(within(pages).getByText(value)).toBeInTheDocument()
    expect(row.closest('li')?.querySelector('img')).toBeNull()
  })
})

describe('requests', () => {
  it("asks for each panel's first tab only, with the view's params, limit 10 and no metrics", async () => {
    const { breakdowns } = renderDashboard(
      '/sites/1?period=custom&from=2026-11-01&to=2026-11-10&source=Google',
    )

    await panelsLoaded()

    expect(propertiesOf(breakdowns)).toEqual([...FIRST_TABS].sort())
    for (const { siteId, query } of breakdowns) {
      expect(siteId).toBe(1)
      expect([...query.keys()].sort()).toEqual([
        'filters',
        'from',
        'limit',
        'period',
        'property',
        'to',
      ])
      expect(query.get('period')).toBe('custom')
      expect(query.get('from')).toBe('2026-11-01')
      expect(query.get('to')).toBe('2026-11-10')
      expect(query.get('filters')).toBe('source==Google')
      expect(query.get('limit')).toBe('10')
    }
  })

  it('a tab switch asks for the new property and shows a skeleton, never the old tab', async () => {
    const held = gate()
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: async (property) => {
        if (property === 'utm_source') await held.opened
        return BREAKDOWN_ROWS[property]
      },
    })
    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })

    await user.click(within(sources).getByRole('tab', { name: 'UTM sources' }))

    await waitFor(() => {
      expect(propertiesOf(breakdowns)).toContain('utm_source')
    })
    const asked = breakdowns.find((request) => request.query.get('property') === 'utm_source')
    expect(asked?.query.get('period')).toBe('30d')
    expect(asked?.query.get('limit')).toBe('10')
    expect(asked?.query.has('metrics')).toBe(false)
    expect(within(sources).getByRole('tab', { name: 'UTM sources' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    // While the new tab loads: a skeleton, and no row at all, not even the old tab's
    expect(rowButtons(sources)).toHaveLength(0)
    expect(querySkeleton(sources)).not.toBeNull()

    held.open()

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: UTM source is newsletter' }),
    ).toBeInTheDocument()
    expectRows(sources, ['UTM source is newsletter'])
    expect(querySkeleton(sources)).toBeNull()
  })

  it("a view change keeps the same tab's list, dimmed, until the new one arrives", async () => {
    const held = gate()
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: async (property, query) => {
        if (query.get('period') !== '7d') return BREAKDOWN_ROWS[property]
        await held.opened
        return property === 'source' ? [{ value: 'Bing', count: 77 }] : BREAKDOWN_ROWS[property]
      },
    })
    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })
    expect(isBusy(sources)).toBe(false)

    await choosePreset(user, /Last 30 days/, 'Last 7 days')

    await waitFor(() => {
      expect(
        breakdowns.some(
          (request) =>
            request.query.get('property') === 'source' && request.query.get('period') === '7d',
        ),
      ).toBe(true)
    })
    // The previous list stays, marked busy, with no skeleton
    await waitFor(() => {
      expect(isBusy(sources)).toBe(true)
    })
    expectRows(sources, ['Source is Google', 'Source is Direct', 'Source is news.example'])
    expect(querySkeleton(sources)).toBeNull()

    held.open()

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Bing' }),
    ).toBeInTheDocument()
    expectRows(sources, ['Source is Bing'])
    await waitFor(() => {
      expect(isBusy(sources)).toBe(false)
    })
  })

  describe('polling', () => {
    beforeEach(() => {
      // Fake time that still moves on by itself, so Testing Library's waits keep working
      vi.useFakeTimers({ shouldAdvanceTime: true })
      vi.setSystemTime(new Date('2026-11-15T12:00:00Z'))
    })

    afterEach(() => {
      vi.useRealTimers()
    })

    /** Renders the dashboard, waits for the four panels, lets a second pass; the count so far. */
    async function panelsShowing(path: string) {
      const view = renderDashboard(path)
      await panelsLoaded()
      await vi.advanceTimersByTimeAsync(1_000)
      return { ...view, before: view.breakdowns.length }
    }

    it("asks for every panel's tab again after 60 s while the period includes today", async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1')

      await vi.advanceTimersByTimeAsync(60_000)

      await vi.waitFor(() => {
        expect(propertiesOf(breakdowns.slice(before))).toEqual([...FIRST_TABS].sort())
      })
    })

    it('waits 60 s between asks, not less', async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1')

      await vi.advanceTimersByTimeAsync(45_000)

      expect(breakdowns).toHaveLength(before)
    })

    it('asks for nothing more on yesterday', async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1?period=yesterday')

      await vi.advanceTimersByTimeAsync(61_000)

      expect(breakdowns).toHaveLength(before)
    })
  })
})

describe('states', () => {
  it('says "No <noun>" and the period on an empty tab, a later tab with its own noun', async () => {
    const { user } = renderDashboard('/sites/1?period=7d', { breakdown: [] })

    const nouns: [string, string][] = [
      ['Sources', 'sources'],
      ['Pages', 'pages'],
      ['Countries', 'countries'],
      ['Devices', 'devices'],
    ]
    for (const [name, noun] of nouns) {
      const panel = await findPanel(name)
      expect(await within(panel).findByText(`No ${noun} in the last 7 days`)).toBeVisible()
      expect(rowButtons(panel)).toHaveLength(0)
      expect(querySkeleton(panel)).toBeNull()
    }

    const devices = await findPanel('Devices')
    await user.click(within(devices).getByRole('tab', { name: 'OS' }))

    expect(
      await within(devices).findByText('No operating systems in the last 7 days'),
    ).toBeVisible()
  })

  it('keeps the capitals of the UTM tabs\' nouns: "No UTM campaigns", "Couldn\'t load UTM sources."', async () => {
    const { user } = renderDashboard('/sites/1?period=7d', {
      breakdown: (property) => (property === 'utm_source' ? internalError() : []),
    })
    const sources = await findPanel('Sources')
    await within(sources).findByText('No sources in the last 7 days')

    await user.click(within(sources).getByRole('tab', { name: 'UTM campaigns' }))
    expect(await within(sources).findByText('No UTM campaigns in the last 7 days')).toBeVisible()

    await user.click(within(sources).getByRole('tab', { name: 'UTM mediums' }))
    expect(await within(sources).findByText('No UTM mediums in the last 7 days')).toBeVisible()

    await user.click(within(sources).getByRole('tab', { name: 'UTM sources' }))
    expect(await within(sources).findByText("Couldn't load UTM sources.")).toBeVisible()
  })

  it('shows "Couldn\'t load <noun>." with Retry on a failure; Retry loads the tab again', async () => {
    let failing = true
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source' && failing ? internalError() : BREAKDOWN_ROWS[property],
    })

    const sources = await findPanel('Sources')
    expect(await within(sources).findByText("Couldn't load sources.")).toBeVisible()
    expect(rowButtons(sources)).toHaveLength(0)
    expect(querySkeleton(sources)).toBeNull()

    failing = false
    await user.click(within(sources).getByRole('button', { name: 'Retry' }))

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    ).toBeInTheDocument()
    expect(within(sources).queryByText("Couldn't load sources.")).not.toBeInTheDocument()
    expect(within(sources).queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  })

  it('names a later tab\'s noun in its failure: "Couldn\'t load operating systems."', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'os' ? internalError() : BREAKDOWN_ROWS[property]),
    })
    const devices = await findPanel('Devices')
    await within(devices).findByRole('button', { name: 'Add filter: Device is Desktop' })

    await user.click(within(devices).getByRole('tab', { name: 'OS' }))

    expect(await within(devices).findByText("Couldn't load operating systems.")).toBeVisible()
    expect(within(devices).getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('shows "Stats are busy. Retrying…" on a 503, with no Retry', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source' ? statsUnavailable() : BREAKDOWN_ROWS[property],
    })

    const sources = await findPanel('Sources')
    expect(await within(sources).findByText('Stats are busy. Retrying…')).toBeVisible()
    expect(within(sources).queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
    expect(rowButtons(sources)).toHaveLength(0)
    expect(querySkeleton(sources)).toBeNull()
  })

  it('a failed panel leaves the cards, the chart and the other panels working', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'device' ? internalError() : BREAKDOWN_ROWS[property]),
    })

    const devices = await findPanel('Devices')
    expect(await within(devices).findByText("Couldn't load devices.")).toBeVisible()
    // One Retry on the page: the failed panel's
    expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(1)
    const others: [string, string][] = [
      ['Sources', 'Source is Google'],
      ['Pages', 'Page is /'],
      ['Countries', `Country is ${countryName('NL')}`],
    ]
    for (const [name, label] of others) {
      expect(
        await within(await findPanel(name)).findByRole('button', { name: `Add filter: ${label}` }),
      ).toBeInTheDocument()
    }
    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Show as table' })).toBeInTheDocument()
  })

  it("shows a failure after a view change, never the previous view's list", async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property, query) =>
        property === 'source' && query.get('period') === '7d'
          ? internalError()
          : BREAKDOWN_ROWS[property],
    })
    const sources = await findPanel('Sources')
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' })

    await choosePreset(user, /Last 30 days/, 'Last 7 days')

    expect(await within(sources).findByText("Couldn't load sources.")).toBeVisible()
    expect(rowButtons(sources)).toHaveLength(0)
  })
})

describe('countries', () => {
  it('names each country, beside a flag hidden from assistive tech', async () => {
    renderDashboard('/sites/1')
    const countries = await findPanel('Countries')

    for (const code of ['NL', 'DE'] as const) {
      const button = await within(countries).findByRole('button', {
        name: `Add filter: Country is ${countryName(code)}`,
      })
      const row = rowOf(button)
      expect(within(row).getByText(countryName(code))).toBeVisible()
      expectHiddenFlag(row, FLAGS[code])
    }
  })

  it('shows ZZ as "Unknown", with no flag, unlike a known country', async () => {
    renderDashboard('/sites/1')
    const countries = await findPanel('Countries')

    const germany = await within(countries).findByRole('button', {
      name: `Add filter: Country is ${countryName('DE')}`,
    })
    expectHiddenFlag(rowOf(germany), FLAGS.DE)
    const unknown = within(countries).getByRole('button', {
      name: 'Add filter: Country is Unknown',
    })
    const row = rowOf(unknown)
    expect(within(row).getByText('Unknown')).toBeVisible()
    expect(row.textContent).not.toMatch(ANY_FLAG)
  })

  it('credits "IP Geolocation by DB-IP" under the list, a link to db-ip.com in a new tab', async () => {
    renderDashboard('/sites/1')
    const countries = await findPanel('Countries')
    await within(countries).findByRole('button', {
      name: `Add filter: Country is ${countryName('NL')}`,
    })

    const link = within(countries).getByRole('link', { name: /DB-IP/ })
    expect(link).toHaveAttribute('href', expect.stringMatching(/^https:\/\/db-ip\.com\/?$/))
    expect(link).toHaveAttribute('target', '_blank')
    expect((link.getAttribute('rel') ?? '').split(/\s+/)).toEqual(
      expect.arrayContaining(['noopener', 'noreferrer']),
    )
    expect(countries).toHaveTextContent(/IP Geolocation by\s*DB-IP/)
    // Under the list: after its last row
    const last = rowButtons(countries).at(-1)
    if (!last) throw new Error('the panel shows no row')
    expect(last.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The credit belongs to Countries alone
    expect(screen.getAllByRole('link', { name: /DB-IP/ })).toHaveLength(1)
  })
})

describe('filter', () => {
  it('a row click sets its value in the URL, keeps the other params and shows the chip', async () => {
    const { router, user } = renderDashboard('/sites/1?period=7d&metric=pageviews')
    const sources = await findPanel('Sources')

    await user.click(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({
        period: '7d',
        metric: 'pageviews',
        source: 'Google',
      })
    })
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument()
  })

  it('a click replaces the value its property had and keeps the other chips', async () => {
    const { router, user } = renderDashboard('/sites/1?source=Direct&country=DE')
    const sources = await findPanel('Sources')

    await user.click(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ source: 'Google', country: 'DE' })
    })
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove filter: Source is Direct' }),
    ).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: `Remove filter: Country is ${countryName('DE')}` }),
    ).toBeInTheDocument()
  })

  it("a row on a later tab sets that tab's property", async () => {
    const { router, user } = renderDashboard('/sites/1')
    const pages = await findPanel('Pages')
    await within(pages).findByRole('button', { name: 'Add filter: Page is /' })

    await user.click(within(pages).getByRole('tab', { name: 'Entry pages' }))
    await user.click(
      await within(pages).findByRole('button', { name: 'Add filter: Entry page is /pricing' }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ entry_page: '/pricing' })
    })
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Entry page is /pricing' }),
    ).toBeInTheDocument()
  })

  it('a value holding ";" shows as text with no filter button: the API\'s filters cannot carry it', async () => {
    const odd = '/shop;jsessionid=abc'
    const { router, user } = renderDashboard('/sites/1?period=7d', {
      breakdown: (property) =>
        property === 'page'
          ? [
              { value: '/', count: 520 },
              { value: odd, count: 130 },
            ]
          : BREAKDOWN_ROWS[property],
    })
    const pages = await findPanel('Pages')
    await within(pages).findByRole('button', { name: 'Add filter: Page is /' })

    const text = within(pages).getByText(odd)
    expect(text).toBeVisible()
    expect(within(pages).queryByRole('button', { name: `Add filter: Page is ${odd}` })).toBeNull()
    expect(text.closest('button')).toBeNull()
    expectRows(pages, ['Page is /'])
    expect(text.closest('[title]')).toHaveAttribute('title', expect.stringMatching(/can.t filter/i))
    // The count, its exact value and the bar stay
    const row = rowOf(text)
    expect(within(row).getByText(formatCompact(130))).toHaveAttribute('title', formatNumber(130))
    expect(barWidth(text)).toBeCloseTo(25, 1)

    await user.click(text)
    expect(Object.fromEntries(searchOf(router))).toEqual({ period: '7d' })
  })

  it('a country row filters by its code; the cards, the chart and every panel then ask with it', async () => {
    const { router, user, aggregates, timeseries, breakdowns } = renderDashboard('/sites/1')
    await panelsLoaded()
    const countries = await findPanel('Countries')

    await user.click(
      within(countries).getByRole('button', {
        name: `Add filter: Country is ${countryName('NL')}`,
      }),
    )

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ country: 'NL' })
    })
    expect(
      await screen.findByRole('button', { name: `Remove filter: Country is ${countryName('NL')}` }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(lastQuery(aggregates).get('filters')).toBe('country==NL')
      expect(lastQuery(timeseries).get('filters')).toBe('country==NL')
    })
    await waitFor(() => {
      const filtered = breakdowns.filter(
        (request) => request.query.get('filters') === 'country==NL',
      )
      expect(propertiesOf(filtered)).toEqual([...FIRST_TABS].sort())
    })
  })
})
