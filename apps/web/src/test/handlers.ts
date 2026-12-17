import { http, HttpResponse, type PathParams } from 'msw'

import type { components, operations } from '@/api/schema'

// Bodies are typed from the generated schema, so a backend change breaks the tests' typecheck
type Schemas = components['schemas']
export type Me = Schemas['Me']
export type Site = Schemas['SiteOut']
type AggregateOut = Schemas['AggregateOut']
type LoginRequest = Schemas['LoginRequest']
type RegisterRequest = Schemas['RegisterRequest']
type VerifyEmailRequest = Schemas['VerifyEmailRequest']
type StatusResponse = Schemas['StatusResponse']

// OpenAPI doesn't declare the API's error shape, so it's typed by hand
export interface ErrorBody {
  error: { code: string; message: string; details: Record<string, unknown> | null }
}

export const REQUEST_ID = 'req-7f3a9c'

export function makeMe(overrides: Partial<Me> = {}): Me {
  return {
    id: '0b6f1d2e-3c4a-4b5c-8d6e-7f8091a2b3c4',
    email: 'ana@example.com',
    email_verified: true,
    organizations: [{ id: '1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f', name: 'ana', role: 'owner' }],
    ...overrides,
  }
}

export function makeSite(site: Pick<Site, 'id' | 'domain'> & Partial<Site>): Site {
  return {
    organization_id: '1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f',
    timezone: 'UTC',
    status: 'active',
    created_at: '2026-11-01T10:00:00Z',
    snippet: `<script defer data-domain="${site.domain}" src="http://localhost:8001/js/p.js"></script>`,
    ...site,
  }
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
  )
}

export const unauthorized = () => errorResponse(401, 'unauthorized', 'Not logged in')

export function fieldErrors(...errors: { loc: string[]; msg: string }[]): HttpResponse<ErrorBody> {
  return errorResponse(422, 'validation_failed', 'Request is invalid', {
    errors: errors.map((e) => ({ ...e, type: 'value_error' })),
  })
}

export function meHandler(me: Me | null) {
  return http.get('/api/v1/me', () => (me ? HttpResponse.json(me) : unauthorized()))
}

export function sitesHandlers(sites: Site[]) {
  return [
    http.get('/api/v1/sites', () => HttpResponse.json(sites)),
    http.get<{ siteId: string }>('/api/v1/sites/:siteId', ({ params }) => {
      const site = sites.find((s) => String(s.id) === params.siteId)
      return site ? HttpResponse.json(site) : errorResponse(404, 'not_found', 'Site not found')
    }),
  ]
}

export type SiteCreate = Schemas['SiteCreate']

export function createSiteHandler(
  answer: Site | (() => HttpResponse<ErrorBody>),
  bodies: SiteCreate[] = [],
) {
  return http.post<PathParams, SiteCreate>('/api/v1/sites', async ({ request }) => {
    bodies.push(await request.json())
    return typeof answer === 'function' ? answer() : HttpResponse.json(answer, { status: 201 })
  })
}

type InstallCheckOut = Schemas['InstallCheck']

export type VerifyAnswer = boolean | ((count: number) => boolean) | number

export function verifyHandler(answer: VerifyAnswer, requests: number[] = []) {
  let count = 0
  return http.get<{ siteId: string }>('/api/v1/sites/:siteId/verify', ({ params }) => {
    count += 1
    requests.push(Number(params.siteId))
    if (typeof answer === 'number') {
      if (answer === 503) return errorResponse(503, 'stats_unavailable', 'Stats are busy')
      if (answer === 404) return errorResponse(404, 'not_found', 'Site not found')
      return errorResponse(answer, 'internal_error', 'Internal server error')
    }
    const body: InstallCheckOut = {
      installed: typeof answer === 'function' ? answer(count) : answer,
    }
    return HttpResponse.json(body)
  })
}

// Any other parameters answer 422, so a query asking for something else shows
export function visitorsHandler(counts: Record<number, number>) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/aggregate',
    ({ params, request }) => {
      const query = new URL(request.url).searchParams
      if (query.get('period') !== '30d' || query.get('metrics') !== 'visitors') {
        return errorResponse(422, 'validation_failed', 'Unexpected stats parameters')
      }
      const value = counts[Number(params.siteId)]
      if (value === undefined) {
        return errorResponse(503, 'stats_unavailable', 'Stats are busy')
      }
      const body: AggregateOut = { results: { visitors: { value, change: null } } }
      return HttpResponse.json(body)
    },
  )
}

type TimeseriesOut = Schemas['TimeseriesOut']
export type TimeseriesPoint = Schemas['TimeseriesPoint']

export const DASHBOARD_METRICS = [
  'visitors',
  'visits',
  'pageviews',
  'bounce_rate',
  'visit_duration',
] as const
export type DashboardMetric = (typeof DASHBOARD_METRICS)[number]
export type Totals = Record<DashboardMetric, number>

export function makeTotals(overrides: Partial<Totals> = {}): Totals {
  return {
    visitors: 845,
    visits: 912,
    pageviews: 2301,
    bounce_rate: 41,
    visit_duration: 151,
    ...overrides,
  }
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
  }
}

export interface StatsRequest {
  siteId: number
  query: URLSearchParams
}

export type StatsAnswer<T> = T | ((query: URLSearchParams) => T | HttpResponse<ErrorBody>)

export const statsUnavailable = () => errorResponse(503, 'stats_unavailable', 'Stats are busy')
export const internalError = () => errorResponse(500, 'internal_error', 'Internal server error')

function asksForAllFive(query: URLSearchParams): boolean {
  const asked = (query.get('metrics') ?? '').split(',').sort()
  return JSON.stringify(asked) === JSON.stringify([...DASHBOARD_METRICS].sort())
}

export function aggregateHandler(answer: StatsAnswer<Totals>, requests: StatsRequest[] = []) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/aggregate',
    ({ params, request }) => {
      const query = new URL(request.url).searchParams
      requests.push({ siteId: Number(params.siteId), query })
      if (!asksForAllFive(query)) {
        return errorResponse(422, 'validation_failed', 'Unexpected stats metrics')
      }
      const totals = typeof answer === 'function' ? answer(query) : answer
      if (totals instanceof HttpResponse) return totals
      const results = Object.fromEntries(
        DASHBOARD_METRICS.map((metric) => [metric, { value: totals[metric], change: null }]),
      )
      const body: AggregateOut = { results }
      return HttpResponse.json(body)
    },
  )
}

export function timeseriesHandler(
  answer: StatsAnswer<TimeseriesPoint[]>,
  requests: StatsRequest[] = [],
) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/timeseries',
    ({ params, request }) => {
      const query = new URL(request.url).searchParams
      requests.push({ siteId: Number(params.siteId), query })
      if (!asksForAllFive(query)) {
        return errorResponse(422, 'validation_failed', 'Unexpected stats metrics')
      }
      const points = typeof answer === 'function' ? answer(query) : answer
      if (points instanceof HttpResponse) return points
      const body: TimeseriesOut = { results: points }
      return HttpResponse.json(body)
    },
  )
}

type RealtimeOut = Schemas['RealtimeOut']

export function realtimeHandler(answer: StatsAnswer<number>, requests: StatsRequest[] = []) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/realtime',
    ({ params, request }) => {
      const query = new URL(request.url).searchParams
      requests.push({ siteId: Number(params.siteId), query })
      if ([...query.keys()].length > 0) {
        return errorResponse(422, 'validation_failed', 'Realtime takes no parameters')
      }
      const visitors = typeof answer === 'function' ? answer(query) : answer
      if (visitors instanceof HttpResponse) return visitors
      const body: RealtimeOut = { visitors }
      return HttpResponse.json(body)
    },
  )
}

type BreakdownOut = Schemas['BreakdownOut']
type BreakdownRow = Schemas['BreakdownRow']
type BreakdownQuery = NonNullable<
  operations['breakdown_api_v1_sites__site_id__stats_breakdown_get']['parameters']['query']
>
export type BreakdownProperty = NonNullable<BreakdownQuery['property']>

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
] satisfies BreakdownProperty[]

function isBreakdownProperty(value: string | null): value is BreakdownProperty {
  return value !== null && BREAKDOWN_PROPERTIES.includes(value)
}

export interface BreakdownItem {
  value: string
  count: number
}

export function orderingMetric(property: BreakdownProperty): 'visitors' | 'visits' {
  return property === 'entry_page' || property === 'exit_page' ? 'visits' : 'visitors'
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
      | Promise<BreakdownItem[] | HttpResponse<ErrorBody>>)

export function breakdownHandler(answer: BreakdownAnswer, requests: StatsRequest[] = []) {
  return http.get<{ siteId: string }>(
    '/api/v1/sites/:siteId/stats/breakdown',
    async ({ params, request }) => {
      const query = new URL(request.url).searchParams
      requests.push({ siteId: Number(params.siteId), query })
      const property = query.get('property')
      if (!isBreakdownProperty(property)) {
        return errorResponse(422, 'validation_failed', 'Unknown breakdown property')
      }
      if (query.has('metrics')) {
        return errorResponse(422, 'validation_failed', 'Unexpected breakdown metrics')
      }
      const limit = Number(query.get('limit') ?? '10')
      const page = Number(query.get('page') ?? '1')
      if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
        return errorResponse(422, 'validation_failed', 'Unexpected breakdown limit')
      }
      if (!Number.isInteger(page) || page < 1) {
        return errorResponse(422, 'validation_failed', 'Unexpected breakdown page')
      }
      const items = typeof answer === 'function' ? await answer(property, query) : answer
      if (items instanceof HttpResponse) return items
      const metric = orderingMetric(property)
      const start = (page - 1) * limit
      const results = items.slice(start, start + limit).map(({ value, count }) => {
        const row: BreakdownRow = {}
        row[property] = value
        row[metric] = count
        return row
      })
      const body: BreakdownOut =
        start + limit < items.length ? { results, next_page: page + 1 } : { results }
      return HttpResponse.json(body)
    },
  )
}

export function sessionHandlers(me: Me = makeMe()) {
  let loggedIn = false
  const logins: LoginRequest[] = []
  const handlers = [
    http.get('/api/v1/me', () => (loggedIn ? HttpResponse.json(me) : unauthorized())),
    http.post<PathParams, LoginRequest>('/api/v1/auth/login', async ({ request }) => {
      logins.push(await request.json())
      loggedIn = true
      return HttpResponse.json(me)
    }),
    http.post('/api/v1/auth/logout', () => {
      loggedIn = false
      return new HttpResponse(null, { status: 204 })
    }),
  ]
  return { handlers, logins }
}

export function registerHandler(bodies: RegisterRequest[] = []) {
  return http.post<PathParams, RegisterRequest>('/api/v1/auth/register', async ({ request }) => {
    bodies.push(await request.json())
    const body: StatusResponse = { status: 'check_inbox' }
    return HttpResponse.json(body, { status: 202 })
  })
}

export function verifyEmailHandler(
  tokens: string[],
  respond: () => HttpResponse<StatusResponse | ErrorBody> = () =>
    HttpResponse.json<StatusResponse>({ status: 'verified' }),
) {
  return http.post<PathParams, VerifyEmailRequest>(
    '/api/v1/auth/verify-email',
    async ({ request }) => {
      tokens.push((await request.json()).token)
      return respond()
    },
  )
}
