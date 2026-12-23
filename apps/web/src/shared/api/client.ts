import createClient, { type Middleware } from 'openapi-fetch';

import { reportApiError } from '@/shared/lib/faro';

import { ApiError, errorFromResponse } from './errors';
import type { paths } from './schema';

type UnauthorizedHandler = () => void;

let onUnauthorized: UnauthorizedHandler | null = null;

// A setter rather than an import, so the client doesn't depend on the router
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  onUnauthorized = handler;
}

// The auth endpoints answer 401 for a wrong password: the login form shows that one
const AUTH_PATH = '/api/v1/auth/';

const errors: Middleware = {
  async onResponse({ response, schemaPath }) {
    if (response.ok) return undefined;
    const body: unknown = await response
      .clone()
      .json()
      .catch(() => null);
    const error = errorFromResponse(response, body);
    // A 4xx is the app working (a wrong form, a missing site); a 5xx is the api failing
    if (error.status >= 500) reportApiError({ route: schemaPath, status: error.status });
    if (error.status === 401 && !schemaPath.startsWith(AUTH_PATH)) onUnauthorized?.();
    throw error;
  },
  onError({ error, schemaPath }) {
    // Already reported in onResponse
    if (error instanceof ApiError) return error;
    // fetch itself failed (offline, DNS, server down); an abort is passed on as it is
    if (error instanceof DOMException && error.name === 'AbortError') return error;
    reportApiError({ route: schemaPath, status: 'network' });
    return new ApiError({ status: 0, code: 'network_error', message: "Can't reach Mieru" });
  },
};

export const api = createClient<paths>({
  baseUrl: '',
  // Read fetch at call time, so a fetch patched after this module loads (tests) is used
  fetch: (request) => globalThis.fetch(request),
});
api.use(errors);
