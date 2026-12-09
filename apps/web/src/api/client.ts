import createClient, { type Middleware } from 'openapi-fetch'

import { ApiError, errorFromResponse } from './errors'
import type { paths } from './schema'

type UnauthorizedHandler = () => void

let onUnauthorized: UnauthorizedHandler | null = null

/**
 * Registers what a 401 does: main.tsx clears the query cache and goes to the login page.
 * A setter rather than an import, so the client doesn't depend on the router.
 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  onUnauthorized = handler
}

// The auth endpoints answer 401 for a wrong password: the login form shows that one
const AUTH_PATH = '/api/v1/auth/'

const errors: Middleware = {
  async onResponse({ response, schemaPath }) {
    if (response.ok) return undefined
    const body: unknown = await response
      .clone()
      .json()
      .catch(() => null)
    const error = errorFromResponse(response, body)
    if (error.status === 401 && !schemaPath.startsWith(AUTH_PATH)) onUnauthorized?.()
    throw error
  },
  onError({ error }) {
    if (error instanceof ApiError) return error
    // fetch itself failed: offline, DNS, the server down. An abort is passed on as it is
    if (error instanceof DOMException && error.name === 'AbortError') return error
    return new ApiError({ status: 0, code: 'network_error', message: "Can't reach Mieru" })
  },
}

/**
 * The one API client, typed from the API's OpenAPI schema. Same origin, so the base URL is
 * empty and the browser sends the session cookie. A non-2xx answer throws an ApiError, so
 * `data` is always set when a call returns.
 */
export const api = createClient<paths>({
  baseUrl: '',
  // Read fetch at call time, so a fetch patched after this module loads (tests) is used
  fetch: (request) => globalThis.fetch(request),
})
api.use(errors)
