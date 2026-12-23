import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { countryName, formatCompact, formatNumber } from '@/shared/lib/format';
import {
  BREAKDOWN_ROWS,
  choosePreset,
  findCard,
  findPanel,
  lastQuery,
  renderDashboard,
  rowButtons,
  searchOf,
} from '@/test/dashboard';
import {
  type BreakdownItem,
  internalError,
  type StatsRequest,
  statsUnavailable,
} from '@/test/handlers';
import { escapeRegExp } from '@/test/text';
import { useLiveFakeTime } from '@/test/time';

const PANEL_TABS = {
  Sources: ['Sources', 'UTM sources', 'UTM mediums', 'UTM campaigns'],
  Pages: ['Pages', 'Entry', 'Exit'],
  Devices: ['Devices', 'Browsers', 'OS'],
} as const;

const FIRST_TABS = ['source', 'page', 'country', 'device'];

function expectRows(panel: HTMLElement, labels: string[]): void {
  const expected = labels.map((label) =>
    within(panel).getByRole('button', { name: `Add filter: ${label}` }),
  );
  expect(rowButtons(panel).map((button) => expected.indexOf(button))).toEqual(
    labels.map((_label, index) => index),
  );
}

// `count` as a word of its own: "480", not "4800"
function holding(count: string): RegExp {
  return new RegExp(`(^|\\s)${escapeRegExp(count)}(\\s|$)`);
}

function querySkeleton(panel: HTMLElement): Element | null {
  return panel.querySelector('[data-slot="skeleton"]');
}

function isBusy(panel: HTMLElement): boolean {
  return (
    panel.getAttribute('aria-busy') === 'true' || panel.querySelector('[aria-busy="true"]') !== null
  );
}

function barWidth(button: HTMLElement): number {
  const row = button.closest('li');
  if (!row) throw new Error('the row is not a list item');
  const bars = Array.from(row.querySelectorAll<HTMLElement>('[style]')).filter(
    (el) => el.style.width !== '',
  );
  expect(bars).toHaveLength(1);
  const width = (bars[0] as HTMLElement).style.width;
  expect(width).toMatch(/%$/);
  return Number.parseFloat(width);
}

async function panelsLoaded(): Promise<void> {
  const firsts: [string, string][] = [
    ['Sources', 'Source is Google'],
    ['Pages', 'Page is /'],
    ['Countries', `Country is ${countryName('NL')}`],
    ['Devices', 'Device is Desktop'],
  ];
  for (const [panel, label] of firsts) {
    await within(await findPanel(panel)).findByRole('button', { name: `Add filter: ${label}` });
  }
}

function propertiesOf(requests: StatsRequest[]): string[] {
  return [...new Set(requests.map((request) => request.query.get('property') ?? ''))].sort();
}

function gate() {
  let release: (() => void) | undefined;
  const opened = new Promise<void>((resolve) => {
    release = resolve;
  });
  return {
    opened,
    open: () => {
      release?.();
    },
  };
}

// Flags were emoji once: a flag is now an image, and no row carries a regional-indicator symbol
const ANY_FLAG = /[\u{1F1E6}-\u{1F1FF}]/u;

function rowOf(button: HTMLElement): HTMLElement {
  const row = button.closest('li');
  if (!row) throw new Error('the row is not a list item');
  return row;
}

// The icon of a row: one inline mark or glyph, or one flag image, always hidden from assistive tech
function glyphsOf(row: HTMLElement): Element[] {
  return Array.from(row.querySelectorAll('svg, img'));
}

function expectIcon(row: HTMLElement): Element {
  const glyphs = glyphsOf(row);
  expect(glyphs).toHaveLength(1);
  const glyph = glyphs[0] as Element;
  expect(glyph.closest('[aria-hidden="true"]')).not.toBeNull();
  expect(row.contains(glyph.closest('[aria-hidden="true"]'))).toBe(true);
  return glyph;
}

function expectNoIcon(row: HTMLElement): void {
  expect(glyphsOf(row)).toHaveLength(0);
}

function markOf(row: HTMLElement): string {
  return expectIcon(row).outerHTML;
}

// A brand logo is a file of the build: an image with an svg URL, never inline markup or a data URL
function expectLogo(row: HTMLElement): Element {
  const glyph = expectIcon(row);
  expect(glyph.tagName).toBe('IMG');
  expect(glyph).toHaveAttribute('aria-hidden', 'true');
  const src = glyph.getAttribute('src') ?? '';
  expect(src).toMatch(/\.svg(\?.*)?$/);
  expect(src).not.toMatch(/^data:/);
  return glyph;
}

// The link glyph, the globe and the generic browser and OS glyphs stay inline svg
function expectInlineGlyph(row: HTMLElement): void {
  expect(expectIcon(row).tagName.toLowerCase()).toBe('svg');
  expect(row.querySelector('img')).toBeNull();
}

async function rowFor(panel: HTMLElement, label: string): Promise<HTMLElement> {
  return rowOf(await within(panel).findByRole('button', { name: `Add filter: ${label}` }));
}

describe('rows', () => {
  it('shows the four panels, Sources, Pages and Devices with their tabs, the first selected', async () => {
    renderDashboard('/sites/1');

    expect(await findPanel('Countries')).toBeInTheDocument();
    for (const [name, labels] of Object.entries(PANEL_TABS)) {
      const panel = await findPanel(name);
      const tabs = within(panel).getAllByRole('tab');
      expect(tabs.map((tab) => tab.textContent.trim())).toEqual(labels);
      expect(within(panel).getByRole('tab', { name: labels[0] })).toHaveAttribute(
        'aria-selected',
        'true',
      );
      for (const label of labels.slice(1)) {
        expect(within(panel).getByRole('tab', { name: label })).toHaveAttribute(
          'aria-selected',
          'false',
        );
      }
    }
  });

  // A narrow screen scrolls the tabs inside the panel, never the page; the journeys measure it
  it('keeps the tabs on one row that scrolls sideways inside the panel', async () => {
    renderDashboard('/sites/1');

    for (const name of Object.keys(PANEL_TABS)) {
      const list = within(await findPanel(name)).getByRole('tablist');
      expect(list).toHaveClass('flex-nowrap', 'overflow-x-auto');
      expect(list).not.toHaveClass('flex-wrap');
    }
  });

  // The tab panel is a Tab stop, so it shows the focus ring like any other
  it('lets the base focus ring show on a tab panel', async () => {
    renderDashboard('/sites/1');

    for (const name of Object.keys(PANEL_TABS)) {
      const tabpanel = within(await findPanel(name)).getByRole('tabpanel');
      expect(tabpanel).toHaveAttribute('tabindex', '0');
      expect(tabpanel).not.toHaveClass('outline-none');
    }
  });

  it('shows Countries, its one tab, as a heading with no tabs', async () => {
    renderDashboard('/sites/1');

    const countries = await findPanel('Countries');
    expect(within(countries).getByRole('heading', { level: 2, name: 'Countries' })).toBeVisible();
    expect(within(countries).queryByRole('tablist')).not.toBeInTheDocument();
    expect(within(countries).queryByRole('tab')).not.toBeInTheDocument();
  });

  it("shows a tab's values in the API's order, 10 at most", async () => {
    const many: BreakdownItem[] = Array.from({ length: 15 }, (_item, index) => ({
      value: `site-${String(index + 1).padStart(2, '0')}.example`,
      count: 300 - index * 10,
    }));
    renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'source' ? many : BREAKDOWN_ROWS[property]),
    });

    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is site-01.example' });

    expectRows(
      sources,
      many.slice(0, 10).map(({ value }) => `Source is ${value}`),
    );
    expect(
      within(sources).queryByRole('button', { name: 'Add filter: Source is site-11.example' }),
    ).not.toBeInTheDocument();
  });

  it('shows each row with its value, and its count compact with the exact one in title', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Google', count: 12_345 },
              { value: 'Direct', count: 980 },
            ]
          : BREAKDOWN_ROWS[property],
    });

    const sources = await findPanel('Sources');
    const google = await within(sources).findByRole('button', {
      name: 'Add filter: Source is Google',
    });
    const row = google.closest('li');
    if (!row) throw new Error('the row is not a list item');

    expect(within(row).getByText('Google')).toBeInTheDocument();
    const count = within(row).getByText(formatCompact(12_345));
    expect(count).toHaveAttribute('title', formatNumber(12_345));
    expect(count.textContent).not.toBe(formatNumber(12_345));
    expect(google).toHaveAccessibleDescription(holding(formatCompact(12_345)));
    const direct = within(sources).getByRole('button', {
      name: 'Add filter: Source is Direct / None',
    });
    expect(direct).toHaveAccessibleDescription(holding('980'));
  });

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
    });

    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' });

    const widths = rowButtons(sources).map(barWidth);
    expect(widths).toHaveLength(3);
    expect(widths[0]).toBeCloseTo(100);
    expect(widths[1]).toBeCloseTo(50);
    expect(widths[2]).toBeCloseTo(25);
  });

  it('names the property and its metric in the column headers: Visits for entry pages', async () => {
    const { user } = renderDashboard('/sites/1');

    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' });
    expect(within(sources).getByText('Source', { exact: true })).toBeInTheDocument();
    expect(within(sources).getByText('Visitors', { exact: true })).toBeInTheDocument();

    const pages = await findPanel('Pages');
    await user.click(within(pages).getByRole('tab', { name: 'Entry' }));

    // The API answers entry pages with visits; the panel reads that metric
    const home = await within(pages).findByRole('button', { name: 'Add filter: Entry page is /' });
    expect(home).toHaveAccessibleDescription(holding('480'));
    expect(within(pages).getByText('Entry page', { exact: true })).toBeInTheDocument();
    expect(within(pages).getByText('Visits', { exact: true })).toBeInTheDocument();
    expect(within(pages).queryByText('Visitors', { exact: true })).not.toBeInTheDocument();
  });

  it('renders a value from visitors as text, never as HTML', async () => {
    const value = '/<img src=x onerror="alert(1)">';
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'page' ? [{ value, count: 40 }] : BREAKDOWN_ROWS[property],
    });

    const pages = await findPanel('Pages');
    const row = await within(pages).findByRole('button', { name: `Add filter: Page is ${value}` });

    expect(within(pages).getByText(value)).toBeInTheDocument();
    expect(row.closest('li')?.querySelector('img')).toBeNull();
  });
});

describe('requests', () => {
  it("asks for each panel's first tab only, with the view's params, limit 10 and no metrics", async () => {
    const { breakdowns } = renderDashboard(
      '/sites/1?period=custom&from=2026-11-01&to=2026-11-10&source=Google',
    );

    await panelsLoaded();

    expect(propertiesOf(breakdowns)).toEqual([...FIRST_TABS].sort());
    for (const { siteId, query } of breakdowns) {
      expect(siteId).toBe(1);
      expect([...query.keys()].sort()).toEqual([
        'filters',
        'from',
        'limit',
        'period',
        'property',
        'to',
      ]);
      expect(query.get('period')).toBe('custom');
      expect(query.get('from')).toBe('2026-11-01');
      expect(query.get('to')).toBe('2026-11-10');
      expect(query.get('filters')).toBe('source==Google');
      expect(query.get('limit')).toBe('10');
    }
  });

  it('a tab switch asks for the new property and shows a skeleton, never the old tab', async () => {
    const held = gate();
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: async (property) => {
        if (property === 'utm_source') await held.opened;
        return BREAKDOWN_ROWS[property];
      },
    });
    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' });

    await user.click(within(sources).getByRole('tab', { name: 'UTM sources' }));

    await waitFor(() => {
      expect(propertiesOf(breakdowns)).toContain('utm_source');
    });
    const asked = breakdowns.find((request) => request.query.get('property') === 'utm_source');
    expect(asked?.query.get('period')).toBe('30d');
    expect(asked?.query.get('limit')).toBe('10');
    expect(asked?.query.has('metrics')).toBe(false);
    expect(within(sources).getByRole('tab', { name: 'UTM sources' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(rowButtons(sources)).toHaveLength(0);
    expect(querySkeleton(sources)).not.toBeNull();

    held.open();

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: UTM source is newsletter' }),
    ).toBeInTheDocument();
    expectRows(sources, ['UTM source is newsletter']);
    expect(querySkeleton(sources)).toBeNull();
  });

  it("a view change keeps the same tab's list, dimmed, until the new one arrives", async () => {
    const held = gate();
    const { user, breakdowns } = renderDashboard('/sites/1', {
      breakdown: async (property, query) => {
        if (query.get('period') !== '7d') return BREAKDOWN_ROWS[property];
        await held.opened;
        return property === 'source' ? [{ value: 'Bing', count: 77 }] : BREAKDOWN_ROWS[property];
      },
    });
    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' });
    expect(isBusy(sources)).toBe(false);

    await choosePreset(user, /Last 30 days/, 'Last 7 days');

    await waitFor(() => {
      expect(
        breakdowns.some(
          (request) =>
            request.query.get('property') === 'source' && request.query.get('period') === '7d',
        ),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(isBusy(sources)).toBe(true);
    });
    expectRows(sources, ['Source is Google', 'Source is Direct / None', 'Source is news.example']);
    expect(querySkeleton(sources)).toBeNull();

    held.open();

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Bing' }),
    ).toBeInTheDocument();
    expectRows(sources, ['Source is Bing']);
    await waitFor(() => {
      expect(isBusy(sources)).toBe(false);
    });
  });

  describe('polling', () => {
    useLiveFakeTime('2026-11-15T12:00:00Z');

    async function panelsShowing(path: string) {
      const view = renderDashboard(path);
      await panelsLoaded();
      await vi.advanceTimersByTimeAsync(1_000);
      return { ...view, before: view.breakdowns.length };
    }

    it("asks for every panel's tab again after 60 s while the period includes today", async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1');

      await vi.advanceTimersByTimeAsync(60_000);

      await vi.waitFor(() => {
        expect(propertiesOf(breakdowns.slice(before))).toEqual([...FIRST_TABS].sort());
      });
    });

    it('waits 60 s between asks, not less', async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1');

      await vi.advanceTimersByTimeAsync(45_000);

      expect(breakdowns).toHaveLength(before);
    });

    it('asks for nothing more on yesterday', async () => {
      const { breakdowns, before } = await panelsShowing('/sites/1?period=yesterday');

      await vi.advanceTimersByTimeAsync(61_000);

      expect(breakdowns).toHaveLength(before);
    });
  });
});

describe('states', () => {
  it('says "No <noun>" and the period on an empty tab, a later tab with its own noun', async () => {
    const { user } = renderDashboard('/sites/1?period=7d', { breakdown: [] });

    const nouns: [string, string][] = [
      ['Sources', 'sources'],
      ['Pages', 'pages'],
      ['Countries', 'countries'],
      ['Devices', 'devices'],
    ];
    for (const [name, noun] of nouns) {
      const panel = await findPanel(name);
      expect(await within(panel).findByText(`No ${noun} in the last 7 days`)).toBeVisible();
      expect(rowButtons(panel)).toHaveLength(0);
      expect(querySkeleton(panel)).toBeNull();
    }

    const devices = await findPanel('Devices');
    await user.click(within(devices).getByRole('tab', { name: 'OS' }));

    expect(
      await within(devices).findByText('No operating systems in the last 7 days'),
    ).toBeVisible();
  });

  it('keeps the capitals of the UTM tabs\' nouns: "No UTM campaigns", "Couldn\'t load UTM sources."', async () => {
    const { user } = renderDashboard('/sites/1?period=7d', {
      breakdown: (property) => (property === 'utm_source' ? internalError() : []),
    });
    const sources = await findPanel('Sources');
    await within(sources).findByText('No sources in the last 7 days');

    await user.click(within(sources).getByRole('tab', { name: 'UTM campaigns' }));
    expect(await within(sources).findByText('No UTM campaigns in the last 7 days')).toBeVisible();

    await user.click(within(sources).getByRole('tab', { name: 'UTM mediums' }));
    expect(await within(sources).findByText('No UTM mediums in the last 7 days')).toBeVisible();

    await user.click(within(sources).getByRole('tab', { name: 'UTM sources' }));
    expect(await within(sources).findByText("Couldn't load UTM sources.")).toBeVisible();
  });

  it('shows "Couldn\'t load <noun>." with Retry on a failure; Retry loads the tab again', async () => {
    let failing = true;
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source' && failing ? internalError() : BREAKDOWN_ROWS[property],
    });

    const sources = await findPanel('Sources');
    expect(await within(sources).findByText("Couldn't load sources.")).toBeVisible();
    expect(rowButtons(sources)).toHaveLength(0);
    expect(querySkeleton(sources)).toBeNull();

    failing = false;
    await user.click(within(sources).getByRole('button', { name: 'Retry' }));

    expect(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    ).toBeInTheDocument();
    expect(within(sources).queryByText("Couldn't load sources.")).not.toBeInTheDocument();
    expect(within(sources).queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
  });

  it('names a later tab\'s noun in its failure: "Couldn\'t load operating systems."', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'os' ? internalError() : BREAKDOWN_ROWS[property]),
    });
    const devices = await findPanel('Devices');
    await within(devices).findByRole('button', { name: 'Add filter: Device is Desktop' });

    await user.click(within(devices).getByRole('tab', { name: 'OS' }));

    expect(await within(devices).findByText("Couldn't load operating systems.")).toBeVisible();
    expect(within(devices).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('shows "Stats are busy. Retrying…" on a 503, with no Retry', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source' ? statsUnavailable() : BREAKDOWN_ROWS[property],
    });

    const sources = await findPanel('Sources');
    expect(await within(sources).findByText('Stats are busy. Retrying…')).toBeVisible();
    expect(within(sources).queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument();
    expect(rowButtons(sources)).toHaveLength(0);
    expect(querySkeleton(sources)).toBeNull();
  });

  it('a failed panel leaves the cards, the chart and the other panels working', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) => (property === 'device' ? internalError() : BREAKDOWN_ROWS[property]),
    });

    const devices = await findPanel('Devices');
    expect(await within(devices).findByText("Couldn't load devices.")).toBeVisible();
    expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(1);
    const others: [string, string][] = [
      ['Sources', 'Source is Google'],
      ['Pages', 'Page is /'],
      ['Countries', `Country is ${countryName('NL')}`],
    ];
    for (const [name, label] of others) {
      expect(
        await within(await findPanel(name)).findByRole('button', { name: `Add filter: ${label}` }),
      ).toBeInTheDocument();
    }
    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Show as table' })).toBeInTheDocument();
  });

  it("shows a failure after a view change, never the previous view's list", async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property, query) =>
        property === 'source' && query.get('period') === '7d'
          ? internalError()
          : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');
    await within(sources).findByRole('button', { name: 'Add filter: Source is Google' });

    await choosePreset(user, /Last 30 days/, 'Last 7 days');

    expect(await within(sources).findByText("Couldn't load sources.")).toBeVisible();
    expect(rowButtons(sources)).toHaveLength(0);
  });
});

describe('countries', () => {
  it('names each country, beside its flag, an image hidden from assistive tech', async () => {
    renderDashboard('/sites/1');
    const countries = await findPanel('Countries');

    for (const code of ['NL', 'DE'] as const) {
      const row = await rowFor(countries, `Country is ${countryName(code)}`);
      expect(within(row).getByText(countryName(code))).toBeVisible();
      const flag = expectIcon(row);
      expect(flag.tagName).toBe('IMG');
      expect(flag).toHaveAttribute('aria-hidden', 'true');
      expect(flag.getAttribute('src')).toMatch(
        new RegExp(`(^|/)${code.toLowerCase()}(-[\\w-]+)?\\.svg(\\?.*)?$`),
      );
      expect(row.textContent).not.toMatch(ANY_FLAG);
    }
  });

  it('shows ZZ as "Unknown" with the neutral glyph, not a flag image, unlike a known country', async () => {
    renderDashboard('/sites/1');
    const countries = await findPanel('Countries');

    const germany = await rowFor(countries, `Country is ${countryName('DE')}`);
    expect(expectIcon(germany).tagName).toBe('IMG');
    const row = await rowFor(countries, 'Country is Unknown');
    expect(within(row).getByText('Unknown')).toBeVisible();
    expect(row.querySelector('img')).toBeNull();
    const glyph = expectIcon(row);
    expect(glyph.tagName.toLowerCase()).toBe('svg');
    expect(row.textContent).not.toMatch(ANY_FLAG);
  });

  it('credits "IP Geolocation by DB-IP" under the list, a link to db-ip.com in a new tab', async () => {
    renderDashboard('/sites/1');
    const countries = await findPanel('Countries');
    await within(countries).findByRole('button', {
      name: `Add filter: Country is ${countryName('NL')}`,
    });

    const link = within(countries).getByRole('link', { name: /DB-IP/ });
    expect(link).toHaveAttribute('href', expect.stringMatching(/^https:\/\/db-ip\.com\/?$/));
    expect(link).toHaveAttribute('target', '_blank');
    expect((link.getAttribute('rel') ?? '').split(/\s+/)).toEqual(
      expect.arrayContaining(['noopener', 'noreferrer']),
    );
    expect(countries).toHaveTextContent(/IP Geolocation by\s*DB-IP/);
    const last = rowButtons(countries).at(-1);
    if (!last) throw new Error('the panel shows no row');
    expect(last.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByRole('link', { name: /DB-IP/ })).toHaveLength(1);
  });
});

describe('icons', () => {
  it('gives each source row one icon hidden from assistive tech: a mark, the link glyph, the globe', async () => {
    renderDashboard('/sites/1');
    const sources = await findPanel('Sources');

    const google = await rowFor(sources, 'Source is Google');
    const direct = await rowFor(sources, 'Source is Direct / None');
    const unknown = await rowFor(sources, 'Source is news.example');

    const icons = [markOf(google), markOf(direct), markOf(unknown)];
    expect(new Set(icons).size).toBe(3);
    expectLogo(google);
    expectInlineGlyph(direct);
    expectInlineGlyph(unknown);
  });

  it('draws a brand as its own logo file, never an inline svg: Google, Chrome, the others a host maps to', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Google', count: 90 },
              { value: 'Hacker News', count: 80 },
              { value: 'github.com', count: 70 },
              { value: 'Bing', count: 60 },
              { value: 'LinkedIn', count: 50 },
              { value: 'ChatGPT', count: 40 },
            ]
          : property === 'browser'
            ? [
                { value: 'Chrome', count: 90 },
                { value: 'Edge', count: 80 },
              ]
            : property === 'os'
              ? [
                  { value: 'Windows', count: 90 },
                  { value: 'macOS', count: 80 },
                ]
              : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');
    const devices = await findPanel('Devices');

    const logos: HTMLElement[] = [];
    for (const label of ['Google', 'Hacker News', 'github.com', 'Bing', 'LinkedIn', 'ChatGPT']) {
      logos.push(await rowFor(sources, `Source is ${label}`));
    }
    await user.click(within(devices).getByRole('tab', { name: 'Browsers' }));
    logos.push(
      await rowFor(devices, 'Browser is Chrome'),
      await rowFor(devices, 'Browser is Edge'),
    );
    await user.click(within(devices).getByRole('tab', { name: 'OS' }));
    logos.push(await rowFor(devices, 'OS is Windows'), await rowFor(devices, 'OS is macOS'));

    const urls = logos.map((row) => expectLogo(row).getAttribute('src'));
    expect(new Set(urls).size).toBe(logos.length);
  });

  it('keeps the generic glyphs inline for a brand with no logo: Yahoo, Yandex, Samsung Internet, ChromeOS', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Yahoo', count: 90 },
              { value: 'Yandex', count: 80 },
              { value: 'blog.example', count: 70 },
            ]
          : property === 'browser'
            ? [
                { value: 'Samsung Internet', count: 90 },
                { value: 'Yandex Browser', count: 80 },
                { value: 'Netscape', count: 70 },
              ]
            : property === 'os'
              ? [
                  { value: 'ChromeOS', count: 90 },
                  { value: 'Plan 9', count: 80 },
                ]
              : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');
    const devices = await findPanel('Devices');

    const globe = markOf(await rowFor(sources, 'Source is blog.example'));
    for (const label of ['Yahoo', 'Yandex']) {
      const row = await rowFor(sources, `Source is ${label}`);
      expectInlineGlyph(row);
      expect(markOf(row)).toBe(globe);
    }
    await user.click(within(devices).getByRole('tab', { name: 'Browsers' }));
    const generic = markOf(await rowFor(devices, 'Browser is Netscape'));
    for (const label of ['Samsung Internet', 'Yandex Browser']) {
      const row = await rowFor(devices, `Browser is ${label}`);
      expectInlineGlyph(row);
      expect(markOf(row)).toBe(generic);
    }
    await user.click(within(devices).getByRole('tab', { name: 'OS' }));
    const genericOs = markOf(await rowFor(devices, 'OS is Plan 9'));
    const chromeOs = await rowFor(devices, 'OS is ChromeOS');
    expectInlineGlyph(chromeOs);
    expect(markOf(chromeOs)).toBe(genericOs);
  });

  it('lets a brand with no svg-logos logo (Baidu, Wikipedia) be a hidden mark of its own', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Baidu', count: 90 },
              { value: 'Wikipedia', count: 80 },
              { value: 'blog.example', count: 70 },
            ]
          : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');

    const globe = markOf(await rowFor(sources, 'Source is blog.example'));
    const baidu = markOf(await rowFor(sources, 'Source is Baidu'));
    const wikipedia = markOf(await rowFor(sources, 'Source is Wikipedia'));
    expect(new Set([globe, baidu, wikipedia]).size).toBe(3);
  });

  it('gives a known host the mark of its brand, and an unknown source or host the same globe', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Hacker News', count: 90 },
              { value: 'news.ycombinator.com', count: 80 },
              { value: 'github.com', count: 70 },
              { value: 'notgithub.com', count: 60 },
              { value: 'blog.example', count: 50 },
            ]
          : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');

    const hackerNews = markOf(await rowFor(sources, 'Source is Hacker News'));
    const hnHost = markOf(await rowFor(sources, 'Source is news.ycombinator.com'));
    const github = markOf(await rowFor(sources, 'Source is github.com'));
    const lookalike = markOf(await rowFor(sources, 'Source is notgithub.com'));
    const blog = markOf(await rowFor(sources, 'Source is blog.example'));

    expect(hnHost).toBe(hackerNews);
    expect(github).not.toBe(hackerNews);
    expect(github).not.toBe(blog);
    expect(lookalike).toBe(blog);
  });

  it('gives a browser row its mark, and an unknown browser the generic glyph', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'browser'
          ? [
              { value: 'Chrome', count: 90 },
              { value: 'Firefox', count: 80 },
              { value: 'Netscape', count: 70 },
              { value: 'Lynx', count: 60 },
            ]
          : BREAKDOWN_ROWS[property],
    });
    const devices = await findPanel('Devices');
    await user.click(within(devices).getByRole('tab', { name: 'Browsers' }));

    const chrome = markOf(await rowFor(devices, 'Browser is Chrome'));
    const firefox = markOf(await rowFor(devices, 'Browser is Firefox'));
    const netscape = markOf(await rowFor(devices, 'Browser is Netscape'));
    const lynx = markOf(await rowFor(devices, 'Browser is Lynx'));

    expect(chrome).not.toBe(firefox);
    expect(netscape).toBe(lynx);
    expect(netscape).not.toBe(chrome);
    expect(netscape).not.toBe(firefox);
  });

  it('gives an OS row its mark, and an unknown OS the generic glyph', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'os'
          ? [
              { value: 'Linux', count: 90 },
              { value: 'Android', count: 80 },
              { value: 'Plan 9', count: 70 },
              { value: 'Haiku', count: 60 },
            ]
          : BREAKDOWN_ROWS[property],
    });
    const devices = await findPanel('Devices');
    await user.click(within(devices).getByRole('tab', { name: 'OS' }));

    const linux = markOf(await rowFor(devices, 'OS is Linux'));
    const android = markOf(await rowFor(devices, 'OS is Android'));
    const plan9 = markOf(await rowFor(devices, 'OS is Plan 9'));
    const haiku = markOf(await rowFor(devices, 'OS is Haiku'));

    expect(linux).not.toBe(android);
    expect(plan9).toBe(haiku);
    expect(plan9).not.toBe(linux);
    expect(plan9).not.toBe(android);
  });

  it('gives a page row no icon, on every page tab', async () => {
    const { user } = renderDashboard('/sites/1');
    const pages = await findPanel('Pages');

    for (const label of ['Page is /', 'Page is /pricing', 'Page is /blog/hello']) {
      expectNoIcon(await rowFor(pages, label));
    }
    await user.click(within(pages).getByRole('tab', { name: 'Entry' }));
    expectNoIcon(await rowFor(pages, 'Entry page is /pricing'));
    await user.click(within(pages).getByRole('tab', { name: 'Exit' }));
    expectNoIcon(await rowFor(pages, 'Exit page is /pricing'));
  });

  it('gives a UTM row no icon, even when its value names a brand', async () => {
    const { user } = renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'utm_source'
          ? [
              { value: 'Google', count: 30 },
              { value: 'newsletter', count: 20 },
            ]
          : property === 'utm_medium'
            ? [{ value: 'github.com', count: 10 }]
            : BREAKDOWN_ROWS[property],
    });
    const sources = await findPanel('Sources');

    await user.click(within(sources).getByRole('tab', { name: 'UTM sources' }));
    expectNoIcon(await rowFor(sources, 'UTM source is Google'));
    expectNoIcon(await rowFor(sources, 'UTM source is newsletter'));
    await user.click(within(sources).getByRole('tab', { name: 'UTM mediums' }));
    expectNoIcon(await rowFor(sources, 'UTM medium is github.com'));
  });

  it('keeps the icon of a row whose value holds ";" and can not filter', async () => {
    renderDashboard('/sites/1', {
      breakdown: (property) =>
        property === 'source'
          ? [
              { value: 'Google', count: 5 },
              { value: 'a;b', count: 4 },
            ]
          : [],
    });
    const sources = await findPanel('Sources');
    await rowFor(sources, 'Source is Google');

    const plain = within(sources)
      .getAllByRole('listitem')
      .find((item) => item.textContent.includes('a;b'));
    expect(plain).toBeDefined();
    expectIcon(plain as HTMLElement);
  });
});

describe('filter', () => {
  it('a row click sets its value in the URL, keeps the other params and shows the chip', async () => {
    const { router, user } = renderDashboard('/sites/1?period=7d&metric=pageviews');
    const sources = await findPanel('Sources');

    await user.click(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    );

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({
        period: '7d',
        metric: 'pageviews',
        source: 'Google',
      });
    });
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument();
  });

  it('a click replaces the value its property had and keeps the other chips', async () => {
    const { router, user } = renderDashboard('/sites/1?source=Direct&country=DE');
    const sources = await findPanel('Sources');

    await user.click(
      await within(sources).findByRole('button', { name: 'Add filter: Source is Google' }),
    );

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ source: 'Google', country: 'DE' });
    });
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Remove filter: Source is Direct' }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: `Remove filter: Country is ${countryName('DE')}` }),
    ).toBeInTheDocument();
  });

  it("a row on a later tab sets that tab's property", async () => {
    const { router, user } = renderDashboard('/sites/1');
    const pages = await findPanel('Pages');
    await within(pages).findByRole('button', { name: 'Add filter: Page is /' });

    await user.click(within(pages).getByRole('tab', { name: 'Entry' }));
    await user.click(
      await within(pages).findByRole('button', { name: 'Add filter: Entry page is /pricing' }),
    );

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ entry_page: '/pricing' });
    });
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Entry page is /pricing' }),
    ).toBeInTheDocument();
  });

  it('a value holding ";" shows as text with no filter button: the API\'s filters cannot carry it', async () => {
    const odd = '/shop;jsessionid=abc';
    const { router, user } = renderDashboard('/sites/1?period=7d', {
      breakdown: (property) =>
        property === 'page'
          ? [
              { value: '/', count: 520 },
              { value: odd, count: 130 },
            ]
          : BREAKDOWN_ROWS[property],
    });
    const pages = await findPanel('Pages');
    await within(pages).findByRole('button', { name: 'Add filter: Page is /' });

    const text = within(pages).getByText(odd);
    expect(text).toBeVisible();
    expect(within(pages).queryByRole('button', { name: `Add filter: Page is ${odd}` })).toBeNull();
    expect(text.closest('button')).toBeNull();
    expectRows(pages, ['Page is /']);
    expect(text.closest('[title]')).toHaveAttribute(
      'title',
      expect.stringMatching(/can.t filter/i),
    );
    const row = rowOf(text);
    expect(within(row).getByText(formatCompact(130))).toHaveAttribute('title', formatNumber(130));
    expect(barWidth(text)).toBeCloseTo(25, 1);

    await user.click(text);
    expect(Object.fromEntries(searchOf(router))).toEqual({ period: '7d' });
  });

  it('a country row filters by its code; the cards, the chart and every panel then ask with it', async () => {
    const { router, user, aggregates, timeseries, breakdowns } = renderDashboard('/sites/1');
    await panelsLoaded();
    const countries = await findPanel('Countries');

    await user.click(
      within(countries).getByRole('button', {
        name: `Add filter: Country is ${countryName('NL')}`,
      }),
    );

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ country: 'NL' });
    });
    expect(
      await screen.findByRole('button', { name: `Remove filter: Country is ${countryName('NL')}` }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(lastQuery(aggregates).get('filters')).toBe('country==NL');
      expect(lastQuery(timeseries).get('filters')).toBe('country==NL');
    });
    await waitFor(() => {
      const filtered = breakdowns.filter(
        (request) => request.query.get('filters') === 'country==NL',
      );
      expect(propertiesOf(filtered)).toEqual([...FIRST_TABS].sort());
    });
  });
});
