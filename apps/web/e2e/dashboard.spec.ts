import { expect, type Locator, type Page, test } from '@playwright/test'

import {
  type Aggregate,
  checkPage,
  durationPattern,
  expectNoAxeViolations,
  standUp,
  stats,
  type Timeseries,
  useTheme,
  valueOf,
} from './stand'

// Sign-up, seeding and a few views: more than Playwright's default 30 s
test.describe.configure({ timeout: 120_000 })

// "Visits" must not match "Visit duration" or "Unique visitors"
const CARDS = {
  visitors: /Unique visitors/,
  visits: /\bVisits\b/,
  pageviews: /Pageviews/,
  bounce_rate: /Bounce rate/,
  visit_duration: /Visit duration/,
} as const

function card(page: Page, metric: keyof typeof CARDS): Locator {
  return page.getByRole('button', { name: CARDS[metric] })
}

/** The five cards show the aggregate's numbers (each under 1,000, so compact is exact). */
async function expectCards(page: Page, aggregate: Aggregate): Promise<void> {
  for (const metric of ['visitors', 'visits', 'pageviews'] as const) {
    await expect(
      card(page, metric).getByText(String(valueOf(aggregate, metric)), { exact: true }),
    ).toBeVisible()
  }
  await expect(
    card(page, 'bounce_rate').getByText(`${String(valueOf(aggregate, 'bounce_rate'))}%`, {
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    card(page, 'visit_duration').getByText(durationPattern(valueOf(aggregate, 'visit_duration'))),
  ).toBeVisible()
}

/** The text of each data row's cells in the chart's table. */
function tableRows(page: Page): Promise<string[][]> {
  return page
    .getByRole('table')
    .locator('tbody tr')
    .evaluateAll((rows) =>
      rows.map((row) =>
        Array.from(row.querySelectorAll('th, td'), (cell) => cell.textContent.trim()),
      ),
    )
}

/** The table holds the timeseries' points of `metric`, oldest first. */
async function expectTable(page: Page, series: Timeseries, metric: string): Promise<void> {
  const values = series.results.map((point) => String(point[metric] ?? 0))
  await expect
    .poll(async () => (await tableRows(page)).map((cells) => cells.at(-1)))
    .toEqual(values)
}

/** Opens the date picker, whose button shows the current period, and picks `preset`. */
async function choosePreset(page: Page, current: RegExp, preset: string): Promise<void> {
  await page.getByRole('button', { name: current }).click()
  await page
    .getByRole('menuitemradio', { name: preset, exact: true })
    .or(page.getByRole('menuitem', { name: preset, exact: true }))
    .or(page.getByRole('option', { name: preset, exact: true }))
    .click()
}

for (const theme of ['light', 'dark'] as const) {
  test(`dashboard: a seeded site's numbers, periods, chart metric and reload (${theme} theme)`, async ({
    page,
  }) => {
    await useTheme(page, theme)
    const { siteId, domain } = await standUp(page, 'dashboard')

    // The last 30 days, the default: the cards show the API's aggregate
    await page.goto(`/sites/${String(siteId)}`)
    await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible()
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: '30d' }))
    await expect(card(page, 'visitors')).toHaveAttribute('aria-pressed', 'true')
    await checkPage(page, theme)

    // The chart draws the area, and the keyboard reads its points: End is the last bucket
    const month = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: '30d',
      metrics: 'visitors',
    })
    const chart = page.getByRole('group', { name: /Unique visitors chart/ })
    await expect(chart.locator('svg path').first()).toBeVisible()
    await chart.focus()
    await page.keyboard.press('End')
    const lastValue = String(month.results.at(-1)?.visitors ?? 0)
    await expect(chart.getByText(`Unique visitors: ${lastValue}`, { exact: true })).toBeVisible()

    // The table of the chart's points, then the last 7 days: the API's day buckets
    await page.getByRole('button', { name: 'Show as table' }).click()
    await choosePreset(page, /Last 30 days/, 'Last 7 days')
    await expect(page).toHaveURL((url) => url.searchParams.get('period') === '7d')
    const week = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: '7d',
      metrics: 'visitors',
    })
    expect(week.results.length).toBeGreaterThanOrEqual(7)
    await expectTable(page, week, 'visitors')
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: '7d' }))
    await checkPage(page, theme)

    // Today: the API's hour buckets, each labelled with its local hour
    await choosePreset(page, /Last 7 days/, 'Today')
    await expect(page).toHaveURL((url) => url.searchParams.get('period') === 'today')
    const today = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: 'today',
      metrics: 'visitors,pageviews',
    })
    await expectTable(page, today, 'visitors')
    await expect
      .poll(async () => (await tableRows(page)).map((cells) => cells[0]))
      .toEqual(today.results.map((point) => point.date.slice(11, 16)))

    // The Pageviews card drives the chart
    await card(page, 'pageviews').click()
    await expect(page).toHaveURL((url) => url.searchParams.get('metric') === 'pageviews')
    await expect(card(page, 'pageviews')).toHaveAttribute('aria-pressed', 'true')
    await expect(card(page, 'visitors')).toHaveAttribute('aria-pressed', 'false')
    await expectTable(page, today, 'pageviews')

    // A reload keeps the view: today, pageviews
    await page.reload()
    await expect(page).toHaveURL(
      (url) =>
        url.pathname === `/sites/${String(siteId)}` &&
        url.searchParams.get('period') === 'today' &&
        url.searchParams.get('metric') === 'pageviews',
    )
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: 'today' }))
    await expect(card(page, 'pageviews')).toHaveAttribute('aria-pressed', 'true')
    await page.getByRole('button', { name: 'Show as table' }).click()
    await expectTable(page, today, 'pageviews')
    await checkPage(page, theme)
  })
}

test('filter: ?source=Google shows its chip and numbers, and removing it brings back the rest', async ({
  page,
}) => {
  const { siteId } = await standUp(page, 'filter')
  const all = await stats<Aggregate>(page, siteId, 'aggregate', { period: '30d' })
  const google = await stats<Aggregate>(page, siteId, 'aggregate', {
    period: '30d',
    filters: 'source==Google',
  })
  // The seed spreads visits over four sources, so the filter changes the numbers
  expect(valueOf(google, 'pageviews')).not.toBe(valueOf(all, 'pageviews'))

  await page.goto(`/sites/${String(siteId)}?source=Google`)
  const remove = page.getByRole('button', { name: 'Remove filter: Source is Google' })
  await expect(remove).toBeVisible()
  await expect(page.getByText('Source is Google', { exact: true })).toBeVisible()
  await expectCards(page, google)
  await expectNoAxeViolations(page)

  await remove.click()

  await expect(page).toHaveURL(
    (url) => url.pathname === `/sites/${String(siteId)}` && !url.searchParams.has('source'),
  )
  await expect(remove).toHaveCount(0)
  await expectCards(page, all)
})
