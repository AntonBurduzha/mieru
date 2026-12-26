import { http, HttpResponse, type PathParams } from 'msw';

import type { components, operations } from '@/shared/api';

// Bodies are typed from the generated schema, so a backend change breaks the tests' typecheck
type Schemas = components['schemas'];
export type Me = Schemas['Me'];
export type Site = Schemas['SiteOut'];
type AggregateOut = Schemas['AggregateOut'];
type LoginRequest = Schemas['LoginRequest'];
type RegisterRequest = Schemas['RegisterRequest'];
type VerifyEmailRequest = Schemas['VerifyEmailRequest'];
type ForgotPasswordRequest = Schemas['ForgotPasswordRequest'];
type ResetPasswordRequest = Schemas['ResetPasswordRequest'];
type StatusResponse = Schemas['StatusResponse'];

// OpenAPI doesn't declare the API's error shape, so it's typed by hand
export interface ErrorBody {
  error: { code: string; message: string; details: Record<string, unknown> | null };
}

export const REQUEST_ID = 'req-7f3a9c';

export function makeMe(overrides: Partial<Me> = {}): Me {
  return {
    id: '0b6f1d2e-3c4a-4b5c-8d6e-7f8091a2b3c4',
    email: 'ana@example.com',
    email_verified: true,
    organizations: [{ id: '1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f', name: 'ana', role: 'owner' }],
    ...overrides,
  };
}

export function makeSite(site: Pick<Site, 'id' | 'domain'> & Partial<Site>): Site {
  return {
    organization_id: '1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f',
    timezone: 'UTC',
    status: 'active',
    created_at: '2026-11-01T10:00:00Z',
    snippet: `<script defer data-domain="${site.domain}" src="http://localhost:8001/js/p.js"></script>`,
    ...site,
  };
}

export function errorResponse(
  status: number,
  code: string,
  message: string,
  details: Record<string, unknown> | null = null,
): HttpResponse<ErrorBody> {
  return HttpResponse.json(
    { error: { code, message, details } },
    { status, headers: { 'X-Request-Id': REQUEST_ID } },
  );
}

export const unauthorized = () => errorResponse(401, 'unauthorized', 'Not logged in');

export function fieldErrors(...errors: { loc: string[]; msg: string }[]): HttpResponse<ErrorBody> {
  return errorResponse(422, 'validation_failed', 'Request is invalid', {
    errors: errors.map((e) => ({ ...e, type: 'value_error' })),
  });
}

export function meHandler(me: Me | null) {
  return http.get('/api/v1/me', () => (me ? HttpResponse.json(me) : unauthorized()));
}

export function sitesHandlers(sites: Site[]) {
  return [
    http.get('/api/v1/sites', () => HttpResponse.json(sites)),
    http.get<{ siteId: string }>('/api/v1/sites/:siteId', ({ params }) => {
      const site = sites.find((s) => String(s.id) === params.siteId);
      return site ? HttpResponse.json(site) : errorResponse(404, 'not_found', 'Site not found');
    }),
  ];
}

export type SiteCreate = Schemas['SiteCreate'];

export function createSiteHandler(
  answer: Site | (() => HttpResponse<ErrorBody>),
  bodies: SiteCreate[] = [],
) {
  return http.post<PathParams, SiteCreate>('/api/v1/sites', async ({ request }) => {
    bodies.push(await request.json());
    return typeof answer === 'function' ? answer() : HttpResponse.json(answer, { status: 201 });
  });
}

type InstallCheckOut = Schemas['InstallCheck'];

export type VerifyAnswer = boolean | ((count: number) => boolean) | number;

export function verifyHandler(answer: VerifyAnswer, requests: number[] = []) {
  let count = 0;
  return http.get<{ siteId: string }>('/api/v1/sites/:siteId/verify', ({ params }) => {
    count += 1;
    requests.push(Number(params.siteId));
    if (typeof answer === 'number') {
      if (answer === 503) return errorResponse(503, 'stats_unavailable', 'Stats are busy');
      if (answer === 404) return errorResponse(404, 'not_found', 'Site not found');
      return errorResponse(answer, 'internal_error', 'Internal server error');
    }
    const body: InstallCheckOut = {
      installed: typeof answer === 'function' ? answer(count) : answer,
    };
    return HttpResponse.json(body);
  });
}

// Any other parameters answer 422, so a query asking for something else shows
export function visitorsHandler(counts: Record<number, number>) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/aggregate',
    ({ params, request }) => {
      const query = new URL(request.url).searchParams;
      if (query.get('period') !== '30d' || query.get('metrics') !== 'visitors') {
        return errorResponse(422, 'validation_failed', 'Unexpected stats parameters');
      }
      const value = counts[Number(params.siteId)];
      if (value === undefined) {
        return errorResponse(503, 'stats_unavailable', 'Stats are busy');
      }
      const body: AggregateOut = { results: { visitors: { value, change: null } } };
      return HttpResponse.json(body);
    },
  );
}

type TimeseriesOut = Schemas['TimeseriesOut'];
export type TimeseriesPoint = Schemas['TimeseriesPoint'];

/** What `/sites` shows of one site: its 30 days' visitors, the change, and the daily trend. */
export interface SiteStats {
  visitors: number;
  /** The change against the previous 30 days; `null` (the default) is none. */
  change?: number | null;
  /** One value per day, oldest first; 30 rising days by default. */
  trend?: number[];
}

const SITE_TREND_DAYS = 30;

/**
 * The two requests a row of `/sites` makes, like the API: the aggregate of `period=30d&metrics=visitors&compare=previous_period`
 * and the timeseries of `period=30d&metrics=visitors`; any other parameters answer 422. A site
 * missing from `stats` answers 503 to both, so its row fails.
 */
export function siteStatsHandlers(stats: Record<number, SiteStats>, requests: StatsRequest[] = []) {
  const asks = (query: URLSearchParams) =>
    query.get('period') === '30d' && query.get('metrics') === 'visitors';
  return [
    statsRoute('aggregate', requests, (query) => {
      if (!asks(query) || query.get('compare') !== 'previous_period') {
        return errorResponse(422, 'validation_failed', 'Unexpected stats parameters');
      }
      const siteId = Number(requests.at(-1)?.siteId);
      const site = stats[siteId];
      if (!site) return errorResponse(503, 'stats_unavailable', 'Stats are busy');
      const body: AggregateOut = {
        results: { visitors: { value: site.visitors, change: site.change ?? null } },
      };
      return HttpResponse.json(body);
    }),
    statsRoute('timeseries', requests, (query) => {
      if (!asks(query) || query.has('compare')) {
        return errorResponse(422, 'validation_failed', 'Unexpected stats parameters');
      }
      const siteId = Number(requests.at(-1)?.siteId);
      const site = stats[siteId];
      if (!site) return errorResponse(503, 'stats_unavailable', 'Stats are busy');
      const values = site.trend ?? Array.from({ length: SITE_TREND_DAYS }, (_, index) => index + 1);
      const first = Date.parse('2026-11-24T00:00:00Z');
      const results: TimeseriesPoint[] = values.map((visitors, index) => ({
        date: new Date(first + index * 86_400_000).toISOString().slice(0, 10),
        visitors,
      }));
      const body: TimeseriesOut = { results };
      return HttpResponse.json(body);
    }),
  ];
}

const DASHBOARD_METRICS = [
  'visitors',
  'visits',
  'pageviews',
  'bounce_rate',
  'visit_duration',
] as const;
export type DashboardMetric = (typeof DASHBOARD_METRICS)[number];
export type Totals = Record<DashboardMetric, number>;

export function makeTotals(overrides: Partial<Totals> = {}): Totals {
  return {
    visitors: 845,
    visits: 912,
    pageviews: 2301,
    bounce_rate: 41,
    visit_duration: 151,
    ...overrides,
  };
}

export function makePoint(date: string, values: Partial<Totals> = {}): TimeseriesPoint {
  return {
    date,
    visitors: 0,
    visits: 0,
    pageviews: 0,
    bounce_rate: 0,
    visit_duration: 0,
    ...values,
  };
}

export interface StatsRequest {
  siteId: number;
  query: URLSearchParams;
}

export type StatsAnswer<T> = T | ((query: URLSearchParams) => T | HttpResponse<ErrorBody>);

export const statsUnavailable = () => errorResponse(503, 'stats_unavailable', 'Stats are busy');
export const internalError = () => errorResponse(500, 'internal_error', 'Internal server error');

// One stats endpoint: records each request in `requests`, then answers it with `respond`
function statsRoute(
  kind: 'aggregate' | 'timeseries' | 'realtime' | 'breakdown',
  requests: StatsRequest[],
  respond: (query: URLSearchParams) => Response | Promise<Response>,
) {
  return http.get<{ siteId: string }>(
    `/api/v1/sites/:siteId/stats/${kind}`,
    ({ params, request }) => {
      const query = new URL(request.url).searchParams;
      requests.push({ siteId: Number(params.siteId), query });
      return respond(query);
    },
  );
}

function asksForAllFive(query: URLSearchParams): boolean {
  const asked = (query.get('metrics') ?? '').split(',').sort();
  return JSON.stringify(asked) === JSON.stringify([...DASHBOARD_METRICS].sort());
}

// Like the API: only `compare=previous_period` is accepted, and only it brings changes and a comparison
function asksForComparison(query: URLSearchParams): boolean | HttpResponse<ErrorBody> {
  const compare = query.get('compare');
  if (compare === null) return false;
  if (compare === 'previous_period') return true;
  return errorResponse(422, 'validation_failed', 'Unexpected compare');
}

/** The change of each card against the previous period: a number, or `null` for none. */
export type Changes = Partial<Record<DashboardMetric, number | null>>;

export function aggregateHandler(
  answer: StatsAnswer<Totals>,
  requests: StatsRequest[] = [],
  changes: Changes = {},
) {
  return statsRoute('aggregate', requests, (query) => {
    if (!asksForAllFive(query)) {
      return errorResponse(422, 'validation_failed', 'Unexpected stats metrics');
    }
    const compare = asksForComparison(query);
    if (compare instanceof HttpResponse) return compare;
    const totals = typeof answer === 'function' ? answer(query) : answer;
    if (totals instanceof HttpResponse) return totals;
    const results = Object.fromEntries(
      DASHBOARD_METRICS.map((metric) => [
        metric,
        { value: totals[metric], change: compare ? (changes[metric] ?? null) : null },
      ]),
    );
    const body: AggregateOut = { results };
    return HttpResponse.json(body);
  });
}

/** The previous period's buckets, paired with the results by index; none is an empty list. */
export type Comparison = TimeseriesPoint[] | ((query: URLSearchParams) => TimeseriesPoint[]);

// One release answers every request, those already waiting and those after it
export function heldAnswer() {
  let release: (points: TimeseriesPoint[]) => void = () => undefined;
  const held = new Promise<TimeseriesPoint[]>((resolve) => {
    release = resolve;
  });
  return { answer: () => held, release };
}

export type TimeseriesAnswer =
  | StatsAnswer<TimeseriesPoint[]>
  | ((query: URLSearchParams) => Promise<TimeseriesPoint[] | HttpResponse<ErrorBody>>);

export function timeseriesHandler(
  answer: TimeseriesAnswer,
  requests: StatsRequest[] = [],
  comparison: Comparison = [],
) {
  return statsRoute('timeseries', requests, async (query) => {
    if (!asksForAllFive(query)) {
      return errorResponse(422, 'validation_failed', 'Unexpected stats metrics');
    }
    const compare = asksForComparison(query);
    if (compare instanceof HttpResponse) return compare;
    const points = typeof answer === 'function' ? await answer(query) : answer;
    if (points instanceof HttpResponse) return points;
    const body: TimeseriesOut = compare
      ? {
          results: points,
          comparison: typeof comparison === 'function' ? comparison(query) : comparison,
        }
      : { results: points };
    return HttpResponse.json(body);
  });
}

type RealtimeOut = Schemas['RealtimeOut'];

export function realtimeHandler(answer: StatsAnswer<number>, requests: StatsRequest[] = []) {
  return statsRoute('realtime', requests, (query) => {
    if ([...query.keys()].length > 0) {
      return errorResponse(422, 'validation_failed', 'Realtime takes no parameters');
    }
    const visitors = typeof answer === 'function' ? answer(query) : answer;
    if (visitors instanceof HttpResponse) return visitors;
    const body: RealtimeOut = { visitors };
    return HttpResponse.json(body);
  });
}

type BreakdownOut = Schemas['BreakdownOut'];
type BreakdownRow = Schemas['BreakdownRow'];
type BreakdownQuery = NonNullable<
  operations['breakdown_api_v1_sites__site_id__stats_breakdown_get']['parameters']['query']
>;
export type BreakdownProperty = NonNullable<BreakdownQuery['property']>;

const BREAKDOWN_PROPERTIES: readonly string[] = [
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
] satisfies BreakdownProperty[];

function isBreakdownProperty(value: string | null): value is BreakdownProperty {
  return value !== null && BREAKDOWN_PROPERTIES.includes(value);
}

export interface BreakdownItem {
  value: string;
  count: number;
}

function orderingMetric(property: BreakdownProperty): 'visitors' | 'visits' {
  return property === 'entry_page' || property === 'exit_page' ? 'visits' : 'visitors';
}

// A function may answer later, to hold a request open
export type BreakdownAnswer =
  | BreakdownItem[]
  | ((
      property: BreakdownProperty,
      query: URLSearchParams,
    ) =>
      | BreakdownItem[]
      | HttpResponse<ErrorBody>
      | Promise<BreakdownItem[] | HttpResponse<ErrorBody>>);

export function breakdownHandler(answer: BreakdownAnswer, requests: StatsRequest[] = []) {
  return statsRoute('breakdown', requests, async (query) => {
    const property = query.get('property');
    if (!isBreakdownProperty(property)) {
      return errorResponse(422, 'validation_failed', 'Unknown breakdown property');
    }
    if (query.has('metrics')) {
      return errorResponse(422, 'validation_failed', 'Unexpected breakdown metrics');
    }
    const limit = Number(query.get('limit') ?? '10');
    const page = Number(query.get('page') ?? '1');
    if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
      return errorResponse(422, 'validation_failed', 'Unexpected breakdown limit');
    }
    if (!Number.isInteger(page) || page < 1) {
      return errorResponse(422, 'validation_failed', 'Unexpected breakdown page');
    }
    const items = typeof answer === 'function' ? await answer(property, query) : answer;
    if (items instanceof HttpResponse) return items;
    const metric = orderingMetric(property);
    const start = (page - 1) * limit;
    const results = items.slice(start, start + limit).map(({ value, count }) => {
      const row: BreakdownRow = {};
      row[property] = value;
      row[metric] = count;
      return row;
    });
    const body: BreakdownOut =
      start + limit < items.length ? { results, next_page: page + 1 } : { results };
    return HttpResponse.json(body);
  });
}

export function sessionHandlers(me: Me = makeMe()) {
  let loggedIn = false;
  const logins: LoginRequest[] = [];
  const handlers = [
    http.get('/api/v1/me', () => (loggedIn ? HttpResponse.json(me) : unauthorized())),
    http.post<PathParams, LoginRequest>('/api/v1/auth/login', async ({ request }) => {
      logins.push(await request.json());
      loggedIn = true;
      return HttpResponse.json(me);
    }),
    http.post('/api/v1/auth/logout', () => {
      loggedIn = false;
      return new HttpResponse(null, { status: 204 });
    }),
  ];
  return { handlers, logins };
}

export function registerHandler(bodies: RegisterRequest[] = []) {
  return http.post<PathParams, RegisterRequest>('/api/v1/auth/register', async ({ request }) => {
    bodies.push(await request.json());
    const body: StatusResponse = { status: 'check_inbox' };
    return HttpResponse.json(body, { status: 202 });
  });
}

type ResendAnswer = HttpResponse<StatusResponse | ErrorBody>;

export const checkInbox = () =>
  HttpResponse.json<StatusResponse>({ status: 'check_inbox' }, { status: 202 });

// The API's own message: the page says it in its own words
export const tooManyEmails = () =>
  errorResponse(429, 'rate_limited', 'Too many attempts, try again later');

/**
 * `POST /api/v1/auth/resend-verification`: counts each post in `posts`, then answers what
 * `respond` gives (202 `check_inbox` by default); a promise holds the request open until it
 * settles.
 */
export function resendVerificationHandler(
  respond: () => ResendAnswer | Promise<ResendAnswer> = checkInbox,
  posts: { count: number } = { count: 0 },
) {
  return http.post('/api/v1/auth/resend-verification', () => {
    posts.count += 1;
    return respond();
  });
}

export function verifyEmailHandler(
  tokens: string[],
  respond: () => HttpResponse<StatusResponse | ErrorBody> = () =>
    HttpResponse.json<StatusResponse>({ status: 'verified' }),
) {
  return http.post<PathParams, VerifyEmailRequest>(
    '/api/v1/auth/verify-email',
    async ({ request }) => {
      tokens.push((await request.json()).token);
      return respond();
    },
  );
}

type AuthAnswer = HttpResponse<StatusResponse | ErrorBody>;

/**
 * `POST /api/v1/auth/forgot-password`: records each body in `bodies`, then answers what `respond`
 * gives (202 `check_inbox` by default, as the API does for a known and an unknown email alike).
 */
export function forgotPasswordHandler(
  bodies: ForgotPasswordRequest[] = [],
  respond: () => AuthAnswer = checkInbox,
) {
  return http.post<PathParams, ForgotPasswordRequest>(
    '/api/v1/auth/forgot-password',
    async ({ request }) => {
      bodies.push(await request.json());
      return respond();
    },
  );
}

/**
 * `POST /api/v1/auth/reset-password`: records each body in `bodies`, then answers what `respond`
 * gives for that post (200 `password_reset` by default); its argument counts the posts from 1.
 */
export function resetPasswordHandler(
  bodies: ResetPasswordRequest[] = [],
  respond: (count: number) => AuthAnswer = () =>
    HttpResponse.json<StatusResponse>({ status: 'password_reset' }),
) {
  return http.post<PathParams, ResetPasswordRequest>(
    '/api/v1/auth/reset-password',
    async ({ request }) => {
      bodies.push(await request.json());
      return respond(bodies.length);
    },
  );
}
