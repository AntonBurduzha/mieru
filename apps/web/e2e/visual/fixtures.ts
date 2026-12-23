import type { Page, Route } from '@playwright/test';

import type { components } from '../../src/shared/api/schema';

type Schemas = components['schemas'];

// The screenshots need no api and no databases: every /api call of the visual project is answered
// from here, typed from the api's schema, with numbers chosen by hand.

/** "Now" for every shot: the last bucket of the chart is this day, the footer's year is 2026. */
export const FIXED_TIME = new Date('2026-12-23T12:00:00Z');

/** The dashboard under test: a verified user's first site, filtered to Germany. */
export const SITE_ID = 1;
export const DASHBOARD_PATH = `/sites/${String(SITE_ID)}?metric=visitors&country=DE`;

const ORG_ID = '0c0d6f0e-7c3e-4b1a-9f7a-2d8f6f3a1b01';
const TIMEZONE = 'Europe/Berlin';

const ME: Schemas['Me'] = {
  id: '5b1a3c52-9d7e-4a66-8c0a-3f2b7d9e4a10',
  email: 'bo@example.com',
  email_verified: true,
  organizations: [{ id: ORG_ID, name: 'bo@example.com', role: 'owner' }],
};

function site(id: number, domain: string, createdAt: string): Schemas['SiteOut'] {
  return {
    id,
    organization_id: ORG_ID,
    domain,
    timezone: TIMEZONE,
    status: 'active',
    created_at: createdAt,
    snippet: `<script defer data-domain="${domain}" src="https://mieru.io/m.js"></script>`,
  };
}

const SITES: Schemas['SiteOut'][] = [
  site(SITE_ID, 'bo-shop.example', '2026-09-02T09:30:00Z'),
  site(2, 'mieru.io', '2026-10-11T14:05:00Z'),
  site(3, 'blog.example.org', '2026-11-03T08:20:00Z'),
  site(4, 'new-site.dev', '2026-12-20T17:45:00Z'),
];

/** Visitors per day, Nov 24 to Dec 23 (30 days, "Last 30 days"); the peak is Mon, Dec 22. */
const DAILY_VISITORS = [
  212, 240, 231, 198, 176, 255, 281, 290, 302, 275, 240, 221, 310, 342, 298, 287, 265, 233, 251,
  301, 334, 356, 329, 298, 276, 248, 310, 365, 388, 342,
];
const FIRST_DAY = Date.UTC(2026, 10, 24);
const DAY_MS = 86_400_000;

const TIMESERIES: Schemas['TimeseriesOut'] = {
  results: DAILY_VISITORS.map((visitors, day) => ({
    date: new Date(FIRST_DAY + day * DAY_MS).toISOString().slice(0, 10),
    visitors,
    visits: Math.round(visitors * 1.3),
    pageviews: Math.round(visitors * 3.7),
    bounce_rate: 41,
    visit_duration: 151,
  })),
};

// The API fills `change` only after comparison exists (D8): until then every card has none
const AGGREGATE: Schemas['AggregateOut'] = {
  results: {
    visitors: { value: 8400 },
    visits: { value: 10900 },
    pageviews: { value: 31200 },
    bounce_rate: { value: 41 },
    visit_duration: { value: 151 },
  },
};

const REALTIME: Schemas['RealtimeOut'] = { visitors: 12 };

type Row = [value: string, count: number];

// One list per property of the breakdown, in the order the panels ask for them. "Direct" is the
// API's name for no referrer; the page shows it as "Direct / None". Countries are ISO codes, which
// the page spells out and draws as flags.
const BREAKDOWNS: Record<string, Row[]> = {
  source: [
    ['Google', 3120],
    ['Direct', 2040],
    ['news.ycombinator.com', 1210],
    ['DuckDuckGo', 640],
    ['github.com', 410],
    ['reddit.com', 380],
    ['Bing', 220],
    ['t.co', 150],
  ],
  utm_source: [
    ['newsletter', 620],
    ['producthunt', 310],
  ],
  utm_medium: [
    ['email', 620],
    ['social', 310],
  ],
  utm_campaign: [
    ['launch', 540],
    ['winter-sale', 390],
  ],
  page: [
    ['/', 5120],
    ['/pricing', 2310],
    ['/blog/privacy-first-analytics', 1640],
    ['/docs/install', 980],
    ['/products/oak-desk', 720],
    ['/about', 340],
  ],
  entry_page: [
    ['/', 3800],
    ['/pricing', 1500],
    ['/blog/privacy-first-analytics', 1240],
    ['/docs/install', 610],
  ],
  exit_page: [
    ['/', 2900],
    ['/pricing', 1700],
    ['/blog/privacy-first-analytics', 1100],
    ['/about', 420],
  ],
  country: [
    ['DE', 2310],
    ['US', 1840],
    ['UA', 1120],
    ['GB', 760],
    ['FR', 540],
    ['PL', 420],
    ['NL', 380],
  ],
  device: [
    ['Desktop', 5240],
    ['Mobile', 2860],
    ['Tablet', 300],
  ],
  browser: [
    ['Chrome', 4610],
    ['Safari', 1980],
    ['Firefox', 1020],
    ['Edge', 560],
    ['Samsung Internet', 130],
  ],
  os: [
    ['Windows', 3120],
    ['macOS', 2310],
    ['iOS', 1640],
    ['Android', 1020],
    ['Linux', 310],
  ],
};

function breakdown(property: string): Schemas['BreakdownOut'] {
  // Entry and exit pages count visits, as the panels ask (`breakdownMetric`)
  const metric = property === 'entry_page' || property === 'exit_page' ? 'visits' : 'visitors';
  const rows = BREAKDOWNS[property] ?? [];
  return {
    results: rows.map(([value, count]) => ({ [property]: value, [metric]: count })),
    // Every list has a longer tail than a panel shows, so every panel offers "Show more"
    next_page: 2,
  };
}

function json(route: Route, body: unknown, status = 200): Promise<void> {
  return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
}

/**
 * Answers every `/api/**` request of `page` from the fixtures above. A request it has no fixture
 * for gets a 404 and is returned in the list, so a shot never silently shows an error state:
 * the spec asserts the list stays empty. Signed out, `/me` answers 401, as for a new visitor.
 */
export async function mockApi(page: Page, { signedIn = true } = {}): Promise<string[]> {
  const unmocked: string[] = [];
  await page.route(
    (url) => url.pathname.startsWith('/api/'),
    (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname.replace(/^\/api\/v1/, '');
      if (route.request().method() !== 'GET') {
        unmocked.push(`${route.request().method()} ${url.pathname}`);
        return json(route, { detail: 'not mocked' }, 404);
      }
      if (path === '/me') {
        return signedIn
          ? json(route, ME)
          : json(route, { error: { code: 'unauthorized', message: 'Log in first.' } }, 401);
      }
      if (path === '/sites') return json(route, SITES);
      const found = /^\/sites\/(\d+)(\/.*)?$/.exec(path);
      const target = SITES.find((s) => s.id === Number(found?.[1]));
      if (found !== null && target !== undefined) {
        switch (found[2]) {
          case undefined:
            return json(route, target);
          case '/verify':
            return json(route, { installed: true } satisfies Schemas['InstallCheck']);
          case '/stats/aggregate':
            return json(route, AGGREGATE);
          case '/stats/timeseries':
            return json(route, TIMESERIES);
          case '/stats/realtime':
            return json(route, REALTIME);
          case '/stats/breakdown':
            return json(route, breakdown(url.searchParams.get('property') ?? ''));
        }
      }
      unmocked.push(`GET ${url.pathname}`);
      return json(route, { detail: 'not mocked' }, 404);
    },
  );
  return unmocked;
}
