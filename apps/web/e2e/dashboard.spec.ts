import { expect, type Locator, type Page, test } from '@playwright/test';

import {
  type Aggregate,
  type Breakdown,
  CARDS,
  checkPage,
  durationPattern,
  expectInside,
  expectNoAxeViolations,
  expectNoSidewaysScroll,
  type Realtime,
  standUp,
  stats,
  type Timeseries,
  useTheme,
  valueOf,
} from './stand';

// Sign-up, seeding and a few views: more than Playwright's default 30 s
test.describe.configure({ timeout: 120_000 });

function card(page: Page, metric: keyof typeof CARDS): Locator {
  return page.getByRole('button', { name: CARDS[metric] });
}

/** The five cards show the aggregate's numbers (each under 1,000, so compact is exact). */
async function expectCards(page: Page, aggregate: Aggregate): Promise<void> {
  for (const metric of ['visitors', 'visits', 'pageviews'] as const) {
    await expect(
      card(page, metric).getByText(String(valueOf(aggregate, metric)), { exact: true }),
    ).toBeVisible();
  }
  await expect(
    card(page, 'bounce_rate').getByText(`${String(valueOf(aggregate, 'bounce_rate'))}%`, {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    card(page, 'visit_duration').getByText(durationPattern(valueOf(aggregate, 'visit_duration'))),
  ).toBeVisible();
}

/** The badge's text for `count`: the number, then "current visitor(s)", maybe after a dot. */
function badgePattern(count: number): RegExp {
  return new RegExp(`^\\W*${String(count)} current ${count === 1 ? 'visitor' : 'visitors'}$`);
}

/**
 * The header's badge shows the API's count of current visitors. Asked again on each try: a
 * seeded event can age past the 5-minute window, and the badge follows within its 30 s poll.
 */
async function expectRealtime(page: Page, siteId: number): Promise<void> {
  await expect
    .poll(
      async () => {
        const { visitors } = await stats<Realtime>(page, siteId, 'realtime');
        return page.getByText(badgePattern(visitors)).count();
      },
      { timeout: 45_000 },
    )
    .toBe(1);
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
    );
}

/** The table holds the timeseries' points of `metric`, oldest first. */
async function expectTable(page: Page, series: Timeseries, metric: string): Promise<void> {
  const values = series.results.map((point) => String(point[metric] ?? 0));
  await expect.poll(async () => (await tableRows(page)).map((cells) => cells[1])).toEqual(values);
}

/** Opens the date picker, whose button shows the current period, and picks `preset`. */
async function choosePreset(page: Page, current: RegExp, preset: string): Promise<void> {
  await page.getByRole('button', { name: current }).click();
  await page
    .getByRole('menuitemradio', { name: preset, exact: true })
    .or(page.getByRole('menuitem', { name: preset, exact: true }))
    .or(page.getByRole('option', { name: preset, exact: true }))
    .click();
}

async function expectTrends(page: Page, buckets: number): Promise<void> {
  for (const metric of Object.keys(CARDS) as (keyof typeof CARDS)[]) {
    await expect(
      card(page, metric).locator('svg[aria-hidden="true"] polyline').first(),
    ).toBeVisible();
  }
  const lines = card(page, 'visitors').locator('polyline');
  await expect(lines.first()).toHaveClass(/\bstroke-primary\b/);
  await expect
    .poll(async () =>
      (
        await lines.evaluateAll((all) =>
          all.map((line) => (line.getAttribute('points') ?? '').trim().split(/\s+/).length),
        )
      ).reduce((sum, count) => sum + count, 0),
    )
    .toBe(buckets);
  await expect(card(page, 'visits').locator('polyline').first()).toHaveClass(
    /\bstroke-muted-foreground\b/,
  );
}

for (const theme of ['light', 'dark'] as const) {
  test(`dashboard: a seeded site's numbers, periods, chart metric and reload (${theme} theme)`, async ({
    page,
  }) => {
    await useTheme(page, theme);
    const { siteId, domain } = await standUp(page, 'dashboard');

    // The last 30 days, the default: the cards show the API's aggregate
    await page.goto(`/sites/${String(siteId)}`);
    await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible();
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: '30d' }));
    await expect(card(page, 'visitors')).toHaveAttribute('aria-pressed', 'true');
    // The header's badge: the API's count of current visitors
    await expectRealtime(page, siteId);
    await checkPage(page, theme);

    // The chart draws the area, and the keyboard reads its points: End is the last bucket
    const month = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: '30d',
      metrics: 'visitors',
    });
    const chart = page.getByRole('group', { name: /Unique visitors chart/ });
    await expect(chart.locator('svg path').first()).toBeVisible();
    await chart.focus();
    await page.keyboard.press('End');
    const lastValue = String(month.results.at(-1)?.visitors ?? 0);
    await expect(chart.getByText(`Unique visitors: ${lastValue}`, { exact: true })).toBeVisible();

    // The table of the chart's points, then the last 7 days: the API's day buckets
    await page.getByRole('button', { name: 'Show as table' }).click();
    await choosePreset(page, /Last 30 days/, 'Last 7 days');
    await expect(page).toHaveURL((url) => url.searchParams.get('period') === '7d');
    const week = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: '7d',
      metrics: 'visitors',
    });
    expect(week.results.length).toBeGreaterThanOrEqual(7);
    await expectTable(page, week, 'visitors');
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: '7d' }));
    await expectTrends(page, week.results.length);
    await checkPage(page, theme);

    // Today: the API's hour buckets, each labelled with its local hour
    await choosePreset(page, /Last 7 days/, 'Today');
    await expect(page).toHaveURL((url) => url.searchParams.get('period') === 'today');
    const today = await stats<Timeseries>(page, siteId, 'timeseries', {
      period: 'today',
      metrics: 'visitors,pageviews',
    });
    await expectTable(page, today, 'visitors');
    await expect
      .poll(async () => (await tableRows(page)).map((cells) => cells[0]))
      .toEqual(today.results.map((point) => point.date.slice(11, 16)));

    // The Pageviews card drives the chart
    await card(page, 'pageviews').click();
    await expect(page).toHaveURL((url) => url.searchParams.get('metric') === 'pageviews');
    await expect(card(page, 'pageviews')).toHaveAttribute('aria-pressed', 'true');
    await expect(card(page, 'visitors')).toHaveAttribute('aria-pressed', 'false');
    await expectTable(page, today, 'pageviews');

    // A reload keeps the view: today, pageviews
    await page.reload();
    await expect(page).toHaveURL(
      (url) =>
        url.pathname === `/sites/${String(siteId)}` &&
        url.searchParams.get('period') === 'today' &&
        url.searchParams.get('metric') === 'pageviews',
    );
    await expectCards(page, await stats(page, siteId, 'aggregate', { period: 'today' }));
    await expect(card(page, 'pageviews')).toHaveAttribute('aria-pressed', 'true');
    await page.getByRole('button', { name: 'Show as table' }).click();
    await expectTable(page, today, 'pageviews');
    await checkPage(page, theme);
  });
}

/** The aggregate with `compare=previous_period`: each metric's change, or null with no previous. */
interface ComparedAggregate extends Aggregate {
  results: Record<string, { value: number; change: number | null }>;
}

/** The timeseries with `compare=previous_period`: the previous range's buckets, by index. */
interface ComparedTimeseries extends Timeseries {
  comparison?: Timeseries['results'];
}

/** The text a card shows for `change`: the percent, the points or the duration, never signed. */
function changeText(metric: keyof typeof CARDS, change: number): string | RegExp {
  const size = Math.abs(change);
  if (metric === 'bounce_rate') return `${String(size)} pts`;
  if (metric === 'visit_duration') return durationPattern(size);
  return `${String(size)}%`;
}

/**
 * The cards show the API's change against the previous period: its size beside the value, the
 * direction in the accessible name, and nothing for a null. Last 7 days: the seed's 20 days
 * leave 30 days without a previous period.
 */
async function expectChanges(page: Page, aggregate: ComparedAggregate): Promise<void> {
  for (const metric of Object.keys(CARDS) as (keyof typeof CARDS)[]) {
    const change = aggregate.results[metric]?.change;
    if (change === null || change === undefined) {
      await expect(card(page, metric)).not.toHaveAccessibleName(/previous period/);
    } else if (change === 0) {
      await expect(card(page, metric)).not.toHaveAccessibleName(/\b(up|down)\b/);
    } else {
      const direction = change > 0 ? 'up' : 'down';
      await expect(card(page, metric)).toHaveAccessibleName(
        new RegExp(`, ${direction} .* on the previous period$`),
      );
      // The value runs straight into the comma, as a sentence reads
      await expect(card(page, metric)).toHaveAccessibleName(/\S, (up|down) /);
      await expect(
        card(page, metric).getByText(changeText(metric, change), { exact: true }),
      ).toBeVisible();
    }
  }
}

for (const theme of ['light', 'dark'] as const) {
  test(`dashboard: the cards' change, the chart's previous period and its table (${theme} theme)`, async ({
    page,
  }) => {
    await useTheme(page, theme);
    const { siteId } = await standUp(page, 'compare');

    await page.goto(`/sites/${String(siteId)}?period=7d`);
    const compared = await stats<ComparedAggregate>(page, siteId, 'aggregate', {
      period: '7d',
      compare: 'previous_period',
    });
    // The seed spreads traffic over 20 days: the week before has some, so a change is not null
    expect(compared.results.visitors?.change).not.toBeNull();
    await expectCards(page, compared);
    await expectChanges(page, compared);

    // The heading, the legend and the dashed line, from the API's comparison
    const series = await stats<ComparedTimeseries>(page, siteId, 'timeseries', {
      period: '7d',
      metrics: 'visitors',
      compare: 'previous_period',
    });
    const previous = series.comparison ?? [];
    expect(previous.length).toBeGreaterThan(0);
    await expect(page.getByRole('heading', { level: 2, name: /per day/ })).toContainText(
      `compared with the previous ${String(previous.length)} days`,
    );
    await expect(page.getByText('This period', { exact: true })).toBeVisible();
    await expect(page.getByText('Previous period', { exact: true })).toBeVisible();
    const chart = page.getByRole('group', { name: /Unique visitors chart/ });
    await expect(chart.locator('svg path').first()).toBeVisible();
    await expect
      .poll(() =>
        chart
          .locator('svg path')
          .evaluateAll(
            (paths) =>
              paths.filter((path) => getComputedStyle(path).strokeDasharray !== 'none').length,
          ),
      )
      .toBeGreaterThan(0);

    // The keyboard reads the last point: its tooltip adds the previous period's value
    await chart.focus();
    await page.keyboard.press('End');
    await expect(chart).toContainText(`prev ${String(previous.at(-1)?.visitors ?? 0)}`);
    await checkPage(page, theme);

    // The table's "Previous" column holds the comparison's values, by index
    await page.getByRole('button', { name: 'Show as table' }).click();
    await expect(page.getByRole('columnheader', { name: 'Previous' })).toBeVisible();
    await expect(page.getByText('Previous period', { exact: true })).toHaveCount(0);
    await expect
      .poll(async () => (await tableRows(page)).map((cells) => cells.at(-1)))
      .toEqual(series.results.map((_, index) => String(previous[index]?.visitors ?? '')));
    await checkPage(page, theme);
  });
}

/** A panel: a section named by its name. */
function panel(page: Page, name: string): Locator {
  return page.getByRole('region', { name, exact: true });
}

/** A description that holds `count` as a word of its own: "48", not "480". */
function holding(count: number): RegExp {
  return new RegExp(`(^|\\s)${String(count)}(\\s|$)`);
}

/** The panels whose first tab the journey checks: its property and the label of its rows. */
const FIRST_TABS = [
  { name: 'Sources', property: 'source', label: 'Source' },
  { name: 'Pages', property: 'page', label: 'Page' },
  { name: 'Devices', property: 'device', label: 'Device' },
] as const;

/**
 * The panel shows the API's breakdown of `property` over the last 30 days, in its order: each
 * row a button "Add filter: <label> is <value>", described by its visitors (each under 1,000,
 * so the compact count is exact).
 */
const DEVICE_NAMES: Record<string, string> = {
  desktop: 'Desktop',
  mobile: 'Mobile',
  tablet: 'Tablet',
};

// The API's value as its row names it: a direct visit reads "Direct / None", a device capitalised
function shownAs(property: string, value: string): string {
  if (property === 'source' && value === 'Direct') return 'Direct / None';
  if (property === 'device') return DEVICE_NAMES[value] ?? value;
  return value;
}

async function expectPanelRows(
  page: Page,
  siteId: number,
  { name, property, label }: (typeof FIRST_TABS)[number],
): Promise<void> {
  const { results } = await stats<Breakdown>(page, siteId, 'breakdown', {
    period: '30d',
    property,
    limit: '10',
  });
  expect(results.length).toBeGreaterThan(0);
  const rows = panel(page, name).getByRole('button', { name: /^Add filter: / });
  await expect(rows).toHaveCount(results.length);
  for (const [index, row] of results.entries()) {
    const value = String(row[property]);
    await expect(rows.nth(index)).toHaveAccessibleName(
      `Add filter: ${label} is ${shownAs(property, value)}`,
    );
    await expect(rows.nth(index)).toHaveAccessibleDescription(holding(Number(row.visitors)));
  }
}

/** Country names as the browser's Intl gives them, as the app does; ZZ is "Unknown". */
function countryNames(page: Page, codes: string[]): Promise<string[]> {
  return page.evaluate((all) => {
    const regions = new Intl.DisplayNames(undefined, { type: 'region', fallback: 'code' });
    return all.map((code) => (code === 'ZZ' ? 'Unknown' : (regions.of(code) ?? code)));
  }, codes);
}

/** A country as the API's breakdown gives it, and its name on the page. */
interface Country {
  code: string;
  name: string;
  visitors: number;
}

/**
 * The Countries panel shows the API's countries over the last 30 days (with `filters`, when
 * given), in its order and by name: each row a button "Add filter: Country is <name>",
 * described by its visitors. Under the list, "IP Geolocation by DB-IP" links to db-ip.com.
 */
async function expectCountries(page: Page, siteId: number, filters?: string): Promise<Country[]> {
  const { results } = await stats<Breakdown>(page, siteId, 'breakdown', {
    period: '30d',
    property: 'country',
    limit: '10',
    ...(filters === undefined ? {} : { filters }),
  });
  expect(results.length).toBeGreaterThan(0);
  const codes = results.map((row) => String(row.country));
  const names = await countryNames(page, codes);
  const countries = panel(page, 'Countries');
  const rows = countries.getByRole('button', { name: /^Add filter: / });
  await expect(rows).toHaveCount(results.length);
  for (const [index, row] of results.entries()) {
    const name = names[index] ?? '';
    await expect(rows.nth(index)).toHaveAccessibleName(`Add filter: Country is ${name}`);
    await expect(rows.nth(index)).toContainText(name);
    await expect(rows.nth(index)).toHaveAccessibleDescription(holding(Number(row.visitors)));
  }

  const credit = countries.getByRole('link', { name: /DB-IP/ });
  await expect(credit).toBeVisible();
  await expect(credit).toHaveAttribute('href', /^https:\/\/db-ip\.com\/?$/);
  await expect(credit).toHaveAttribute('target', '_blank');
  await expect(credit).toHaveAttribute('rel', /\bnoopener\b/);
  await expect(credit).toHaveAttribute('rel', /\bnoreferrer\b/);
  await expect(countries).toContainText(/IP Geolocation by\s*DB-IP/);

  return results.map((row, index) => ({
    code: String(row.country),
    name: names[index] ?? '',
    visitors: Number(row.visitors),
  }));
}

for (const theme of ['light', 'dark'] as const) {
  test(`dashboard panels: first tabs, UTM campaigns, the badge and 320 px wide (${theme} theme)`, async ({
    page,
  }) => {
    await useTheme(page, theme);
    const { siteId, domain } = await standUp(page, 'panels');

    await page.goto(`/sites/${String(siteId)}`);
    await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible();
    for (const tab of FIRST_TABS) {
      await expectPanelRows(page, siteId, tab);
    }
    // Countries: the API's countries by name, ZZ as "Unknown", and the DB-IP credit
    await expectCountries(page, siteId);

    // The UTM campaigns tab: the seed's one campaign, with the API's count
    const sources = panel(page, 'Sources');
    const campaigns = sources.getByRole('tab', { name: 'UTM campaigns', exact: true });
    await campaigns.click();
    await expect(campaigns).toHaveAttribute('aria-selected', 'true');
    const utm = await stats<Breakdown>(page, siteId, 'breakdown', {
      period: '30d',
      property: 'utm_campaign',
      limit: '10',
    });
    const launch = utm.results.find((row) => row.utm_campaign === 'launch');
    expect(launch).toBeDefined();
    const launchRow = sources.getByRole('button', { name: 'Add filter: UTM campaign is launch' });
    await expect(launchRow).toBeVisible();
    await expect(launchRow).toHaveAccessibleDescription(holding(Number(launch?.visitors)));
    await expect(sources.getByRole('button', { name: /^Add filter: Source is / })).toHaveCount(0);

    // The header's badge: the API's count of current visitors
    await expectRealtime(page, siteId);
    await checkPage(page, theme);

    // At 320 px the page doesn't scroll sideways, and the Sources tabs stay on one row that
    // scrolls inside the panel: each tab, reached by the keyboard either way, comes fully into
    // the tab list's own box, not merely the viewport
    await expectNoSidewaysScroll(page, 320);
    await expect(campaigns).toBeVisible();
    const tabs = await sources.getByRole('tab').all();
    const tops = await Promise.all(tabs.map(async (tab) => (await tab.boundingBox())?.y));
    expect(new Set(tops).size).toBe(1);
    const tabList = sources.getByRole('tablist');
    const expectInList = async (tab: Locator) => {
      await expect(tab).toBeFocused();
      await expectInside(tab, 320);
      const list = await tabList.boundingBox();
      const box = await tab.boundingBox();
      if (!list || !box) throw new Error('the tab or its list has no box');
      expect(box.x).toBeGreaterThanOrEqual(list.x);
      expect(box.x + box.width).toBeLessThanOrEqual(list.x + list.width);
    };
    await campaigns.focus();
    await page.keyboard.press('Home');
    for (const [index, tab] of tabs.entries()) {
      if (index > 0) await page.keyboard.press('ArrowRight');
      await expectInList(tab);
    }
    for (const tab of tabs.toReversed().slice(1)) {
      await page.keyboard.press('ArrowLeft');
      await expectInList(tab);
    }
    await expectNoSidewaysScroll(page, 320);
  });
}

test('filter: a source row, then a country row, filter the dashboard; a reload keeps both; removing the chips brings back the rest', async ({
  page,
}) => {
  const { siteId } = await standUp(page, 'filter');
  const all = await stats<Aggregate>(page, siteId, 'aggregate', { period: '30d' });
  const google = await stats<Aggregate>(page, siteId, 'aggregate', {
    period: '30d',
    filters: 'source==Google',
  });
  // The seed spreads visits over four sources, so the filter changes the numbers
  expect(valueOf(google, 'pageviews')).not.toBe(valueOf(all, 'pageviews'));

  await page.goto(`/sites/${String(siteId)}`);
  await expectCards(page, all);

  // A click on the Sources panel's Google row filters the whole dashboard
  await panel(page, 'Sources')
    .getByRole('button', { name: 'Add filter: Source is Google', exact: true })
    .click();
  await expect(page).toHaveURL(
    (url) =>
      url.pathname === `/sites/${String(siteId)}` && url.searchParams.get('source') === 'Google',
  );
  const removeSource = page.getByRole('button', { name: 'Remove filter: Source is Google' });
  await expect(removeSource).toBeVisible();
  await expect(page.getByText('Source is Google', { exact: true })).toBeVisible();
  await expectCards(page, google);
  const googleCountries = await expectCountries(page, siteId, 'source==Google');

  // A country row adds a second filter; its code goes to the URL, its name to the chip
  const country = googleCountries.find(({ code }) => code !== 'ZZ');
  if (!country) throw new Error('the seed gave Google no known country');
  const both = `source==Google;country==${country.code}`;
  await panel(page, 'Countries')
    .getByRole('button', { name: `Add filter: Country is ${country.name}`, exact: true })
    .click();
  const bothInUrl = (url: URL) =>
    url.searchParams.get('source') === 'Google' && url.searchParams.get('country') === country.code;
  await expect(page).toHaveURL(bothInUrl);
  const removeCountry = page.getByRole('button', {
    name: `Remove filter: Country is ${country.name}`,
  });
  await expect(removeCountry).toBeVisible();
  await expect(removeSource).toBeVisible();
  const googleIn = await stats<Aggregate>(page, siteId, 'aggregate', {
    period: '30d',
    filters: both,
  });
  await expectCards(page, googleIn);
  await expectCountries(page, siteId, both);

  // A reload keeps both filters, their chips and the numbers
  await page.reload();
  await expect(page).toHaveURL(bothInUrl);
  await expect(removeSource).toBeVisible();
  await expect(removeCountry).toBeVisible();
  await expectCards(page, googleIn);
  await expectNoAxeViolations(page);

  // Removing both chips brings back the rest
  await removeSource.click();
  await expect(page).toHaveURL(
    (url) => !url.searchParams.has('source') && url.searchParams.get('country') === country.code,
  );
  await expect(removeSource).toHaveCount(0);
  await removeCountry.click();
  await expect(page).toHaveURL(
    (url) =>
      url.pathname === `/sites/${String(siteId)}` &&
      !url.searchParams.has('source') &&
      !url.searchParams.has('country'),
  );
  await expect(removeCountry).toHaveCount(0);
  await expectCards(page, all);
});

test('filter: "+ Add filter" lists the properties, loads the source values and filters by one', async ({
  page,
}) => {
  const { siteId } = await standUp(page, 'addfilter');
  const all = await stats<Aggregate>(page, siteId, 'aggregate', { period: '30d' });
  const { results } = await stats<Breakdown>(page, siteId, 'breakdown', {
    period: '30d',
    property: 'source',
    limit: '100',
  });
  // "Direct" is shown under another name in places: pick a named source
  const source = results.map((row) => String(row.source)).find((value) => value !== 'Direct');
  if (source === undefined) throw new Error('the seed gave the site no named source');
  const filtered = await stats<Aggregate>(page, siteId, 'aggregate', {
    period: '30d',
    filters: `source==${source}`,
  });
  expect(valueOf(filtered, 'pageviews')).not.toBe(valueOf(all, 'pageviews'));

  await page.goto(`/sites/${String(siteId)}`);
  await expectCards(page, all);

  // The menu lists every property; opening one loads its values, and nothing reaches the URL
  const addFilter = page.getByRole('button', { name: 'Add filter', exact: true });
  await addFilter.click();
  const properties = page.getByRole('menu').getByRole('menuitem');
  await expect(properties).toHaveCount(11);
  await page.getByRole('menuitem', { name: 'Source', exact: true }).click();
  const values = page.getByRole('menu', { name: 'Source', exact: true });
  await expect(values.getByRole('menuitem', { name: source, exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('source')).toBe(false);

  // Picking a value filters the whole dashboard, and the property leaves the menu
  await values.getByRole('menuitem', { name: source, exact: true }).click();
  await expect(page).toHaveURL(
    (url) =>
      url.pathname === `/sites/${String(siteId)}` && url.searchParams.get('source') === source,
  );
  await expect(
    page.getByRole('button', { name: `Remove filter: Source is ${source}` }),
  ).toBeVisible();
  await expectCards(page, filtered);
  await addFilter.click();
  await expect(properties).toHaveCount(10);
  await expect(page.getByRole('menuitem', { name: 'Source', exact: true })).toHaveCount(0);
  await page.keyboard.press('Escape');
  // The menu's exit animation ends, and Radix lifts its aria-hidden from the page, before axe runs
  await expect(page.getByRole('menu')).toHaveCount(0);
  await expectNoAxeViolations(page);
});

test('filter: at 320 px the Add filter submenu stays on the screen', async ({ page }) => {
  const { siteId } = await standUp(page, 'addfilter-narrow');

  await page.goto(`/sites/${String(siteId)}`);
  await expectNoSidewaysScroll(page, 320);
  await page.getByRole('button', { name: 'Add filter', exact: true }).click();
  await page.getByRole('menuitem', { name: 'Source', exact: true }).click();
  const values = page.getByRole('menu', { name: 'Source', exact: true });
  const items = values.getByRole('menuitem');
  await expect(items.first()).toBeVisible();

  // The fixed menu can't be scrolled to: each value must fit inside the 320 px screen
  await expectInside(values, 320);
  for (const item of await items.all()) await expectInside(item, 320);
});
