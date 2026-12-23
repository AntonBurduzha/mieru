import { createMemoryHistory } from '@tanstack/react-router';
import { describe, expect, it } from 'vitest';

import { createAppRouter } from '@/app/router';
import { createTestQueryClient } from '@/test/render';

import {
  dashboardSearch,
  FILTER_PARAMS,
  statsParams,
  toApiFilters,
  withFilter,
  withoutFilter,
} from './search';

const DEFAULTS = { period: '30d', metric: 'visitors' };

describe('the dashboard search schema', () => {
  it('fills in the defaults: the last 30 days, unique visitors, no filters', () => {
    expect(dashboardSearch.parse({})).toEqual(DEFAULTS);
  });

  it.each(['today', 'yesterday', '7d', '30d', 'month', '12mo'])('keeps the period %s', (period) => {
    expect(dashboardSearch.parse({ period })).toEqual({ ...DEFAULTS, period });
  });

  it.each(['visitors', 'visits', 'pageviews', 'bounce_rate', 'visit_duration'])(
    'keeps the metric %s',
    (metric) => {
      expect(dashboardSearch.parse({ metric })).toEqual({ ...DEFAULTS, metric });
    },
  );

  it.each([
    ['an unknown period', { period: 'week' }],
    ['a period that is not a string', { period: 7 }],
    ['an unknown metric', { metric: 'revenue' }],
    ['a metric that has no card', { metric: 'events' }],
  ])('falls back to the default for %s', (_name, search) => {
    expect(dashboardSearch.parse(search)).toEqual(DEFAULTS);
  });

  it('keeps a custom range with both dates', () => {
    expect(
      dashboardSearch.parse({ period: 'custom', from: '2026-11-03', to: '2026-11-10' }),
    ).toEqual({ ...DEFAULTS, period: 'custom', from: '2026-11-03', to: '2026-11-10' });
  });

  it('keeps a custom range of one day', () => {
    expect(
      dashboardSearch.parse({ period: 'custom', from: '2026-11-03', to: '2026-11-03' }),
    ).toEqual({ ...DEFAULTS, period: 'custom', from: '2026-11-03', to: '2026-11-03' });
  });

  it('keeps a custom range of 366 days, both ends counted', () => {
    expect(
      dashboardSearch.parse({ period: 'custom', from: '2025-01-01', to: '2026-01-01' }),
    ).toEqual({ ...DEFAULTS, period: 'custom', from: '2025-01-01', to: '2026-01-01' });
  });

  it.each([
    ['without from', { period: 'custom', to: '2026-11-10' }],
    ['without to', { period: 'custom', from: '2026-11-03' }],
    ['without dates', { period: 'custom' }],
    ['with from after to', { period: 'custom', from: '2026-11-10', to: '2026-11-03' }],
    ['of 367 days', { period: 'custom', from: '2025-01-01', to: '2026-01-02' }],
    ['with a month 13', { period: 'custom', from: '2026-13-01', to: '2026-11-10' }],
    ['with February 30', { period: 'custom', from: '2026-02-30', to: '2026-03-10' }],
    ['with a date in another format', { period: 'custom', from: '03/11/2026', to: '2026-11-10' }],
    ['with a word for a date', { period: 'custom', from: 'yesterday', to: '2026-11-10' }],
  ])('turns a custom range %s into the last 30 days', (_name, search) => {
    expect(dashboardSearch.parse(search)).toEqual(DEFAULTS);
  });

  it('drops from and to when the period is not custom', () => {
    expect(dashboardSearch.parse({ period: '7d', from: '2026-11-03', to: '2026-11-10' })).toEqual({
      ...DEFAULTS,
      period: '7d',
    });
  });

  it('keeps every filter param', () => {
    const filters = {
      source: 'Google',
      utm_source: 'newsletter',
      utm_medium: 'email',
      utm_campaign: 'launch',
      page: '/pricing',
      entry_page: '/',
      exit_page: '/docs',
      country: 'DE',
      device: 'mobile',
      browser: 'Firefox',
      os: 'Linux',
    };

    expect(dashboardSearch.parse(filters)).toEqual({ ...DEFAULTS, ...filters });
  });

  it('drops a filter whose value holds ";", and keeps the others', () => {
    expect(dashboardSearch.parse({ source: 'Google;country==DE', page: '/pricing' })).toEqual({
      ...DEFAULTS,
      page: '/pricing',
    });
  });

  it('keeps a filter value of 2,000 characters', () => {
    const page = `/${'a'.repeat(1999)}`;

    expect(dashboardSearch.parse({ page })).toEqual({ ...DEFAULTS, page });
  });

  it('drops a filter value of 2,001 characters', () => {
    expect(dashboardSearch.parse({ page: `/${'a'.repeat(2000)}`, country: 'DE' })).toEqual({
      ...DEFAULTS,
      country: 'DE',
    });
  });
});

describe('defaults in the URL', () => {
  // Through the route's search middlewares, from plain strings as a URL holds them
  function hrefOf(search: Record<string, string>): URLSearchParams {
    const router = createAppRouter({
      queryClient: createTestQueryClient(),
      history: createMemoryHistory({ initialEntries: ['/'] }),
    });
    const location = router.buildLocation({
      to: '/sites/$siteId',
      params: { siteId: 1 },
      search,
    } as never);
    return new URLSearchParams(location.searchStr);
  }

  it('leaves out the default period and metric', () => {
    const search = hrefOf({ period: '30d', metric: 'visitors', source: 'Google' });

    expect(Object.fromEntries(search)).toEqual({ source: 'Google' });
  });

  it('keeps a period and a metric that are not the defaults', () => {
    const search = hrefOf({ period: '7d', metric: 'pageviews' });

    expect(Object.fromEntries(search)).toEqual({ period: '7d', metric: 'pageviews' });
  });
});

describe('FILTER_PARAMS', () => {
  it("lists the eleven filters in the API's order", () => {
    expect(FILTER_PARAMS).toEqual([
      'source',
      'utm_source',
      'utm_medium',
      'utm_campaign',
      'page',
      'entry_page',
      'exit_page',
      'country',
      'device',
      'browser',
      'os',
    ]);
  });
});

describe('toApiFilters', () => {
  it('is undefined without filters', () => {
    expect(toApiFilters(dashboardSearch.parse({ period: '7d' }))).toBeUndefined();
  });

  it("joins the filters in the API's order, whatever the URL's order", () => {
    const search = dashboardSearch.parse({ country: 'DE', source: 'Google' });

    expect(toApiFilters(search)).toBe('source==Google;country==DE');
  });

  it('keeps "==" inside a value, which the API splits off at the first one', () => {
    expect(toApiFilters(dashboardSearch.parse({ page: '/a==b' }))).toBe('page==/a==b');
  });
});

describe('statsParams', () => {
  it('is the period alone by default', () => {
    expect(statsParams(dashboardSearch.parse({}))).toEqual({ period: '30d' });
  });

  it('carries the dates of a custom range', () => {
    const search = dashboardSearch.parse({
      period: 'custom',
      from: '2026-11-03',
      to: '2026-11-10',
    });

    expect(statsParams(search)).toEqual({ period: 'custom', from: '2026-11-03', to: '2026-11-10' });
  });

  it('carries the filters', () => {
    const search = dashboardSearch.parse({ period: '7d', country: 'DE', source: 'Google' });

    expect(statsParams(search)).toEqual({ period: '7d', filters: 'source==Google;country==DE' });
  });

  it('leaves out the chart metric, so a card click asks for nothing new', () => {
    expect(statsParams(dashboardSearch.parse({ metric: 'pageviews' }))).toEqual({ period: '30d' });
  });
});

describe('withFilter and withoutFilter', () => {
  it('withFilter adds a filter and keeps the rest of the view', () => {
    const search = dashboardSearch.parse({ period: '7d', metric: 'pageviews' });

    expect(withFilter(search, 'source', 'Google')).toEqual(
      dashboardSearch.parse({ period: '7d', metric: 'pageviews', source: 'Google' }),
    );
  });

  it('withFilter replaces the value of a filter already set', () => {
    const search = dashboardSearch.parse({ source: 'Google' });

    expect(withFilter(search, 'source', 'news.example')).toEqual(
      dashboardSearch.parse({ source: 'news.example' }),
    );
  });

  it('withoutFilter removes one filter and keeps the others', () => {
    const search = dashboardSearch.parse({ period: '7d', source: 'Google', country: 'DE' });

    expect(withoutFilter(search, 'source')).toEqual(
      dashboardSearch.parse({ period: '7d', country: 'DE' }),
    );
  });

  it('neither changes the search it was given', () => {
    const search = dashboardSearch.parse({ source: 'Google' });

    withFilter(search, 'country', 'DE');
    withoutFilter(search, 'source');

    expect(search).toEqual(dashboardSearch.parse({ source: 'Google' }));
  });
});
