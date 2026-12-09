import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { api, setUnauthorizedHandler } from '@/api/client'
import { ApiError, isApiError } from '@/api/errors'
import {
  errorResponse,
  makeMe,
  makeSite,
  meHandler,
  REQUEST_ID,
  sitesHandlers,
  unauthorized,
} from '@/test/handlers'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'

/** The error a call rejects with; fails the test when the call succeeds. */
async function rejection(call: Promise<unknown>): Promise<unknown> {
  try {
    await call
  } catch (error) {
    return error
  }
  throw new Error('expected the call to fail, and it succeeded')
}

describe('api', () => {
  it('returns the body of a 2xx answer', async () => {
    const me = makeMe()
    server.use(meHandler(me))

    const { data } = await api.GET('/api/v1/me')

    expect(data).toEqual(me)
  })

  it('turns an error answer into an ApiError with status, code, message, details and request id', async () => {
    server.use(
      http.post('/api/v1/auth/register', () =>
        errorResponse(422, 'validation_failed', 'Password is too common', {
          reason: 'too_common',
        }),
      ),
    )

    const error = await rejection(
      api.POST('/api/v1/auth/register', {
        body: { email: 'ana@example.com', password: 'password123456' },
      }),
    )

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toBeInstanceOf(Error)
    expect(error).toMatchObject({
      status: 422,
      code: 'validation_failed',
      message: 'Password is too common',
      details: { reason: 'too_common' },
      requestId: REQUEST_ID,
    })
  })

  it('turns an answer without the error shape into an ApiError with its status', async () => {
    // A proxy's own page, not the API's JSON
    server.use(
      http.get('/api/v1/sites', () => new HttpResponse('<h1>Bad Gateway</h1>', { status: 502 })),
    )

    const error = await rejection(api.GET('/api/v1/sites'))

    expect(isApiError(error)).toBe(true)
    expect(error).toMatchObject({ status: 502 })
  })

  it('turns a network failure into an ApiError with status 0 and code network_error', async () => {
    server.use(http.get('/api/v1/sites', () => HttpResponse.error()))

    const error = await rejection(api.GET('/api/v1/sites'))

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 0, code: 'network_error' })
  })

  it('isApiError tells an ApiError from any other value', async () => {
    server.use(http.get('/api/v1/sites', () => errorResponse(404, 'not_found', 'Not found')))
    const apiError = await rejection(api.GET('/api/v1/sites'))

    expect(isApiError(apiError)).toBe(true)
    expect(isApiError(new Error('Not found'))).toBe(false)
    expect(isApiError({ status: 404, code: 'not_found', message: 'Not found' })).toBe(false)
    expect(isApiError(undefined)).toBe(false)
  })

  it('calls the registered handler on a 401, and the call still fails', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    server.use(http.get('/api/v1/sites', () => unauthorized()))

    const error = await rejection(api.GET('/api/v1/sites'))

    expect(handler).toHaveBeenCalledOnce()
    expect(error).toMatchObject({ status: 401, code: 'unauthorized' })
  })

  it('leaves a 401 from the login request to the login form', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    server.use(
      http.post('/api/v1/auth/login', () =>
        errorResponse(401, 'unauthorized', 'Invalid email or password'),
      ),
    )

    const error = await rejection(
      api.POST('/api/v1/auth/login', { body: { email: 'ana@example.com', password: 'wrong' } }),
    )

    expect(handler).not.toHaveBeenCalled()
    expect(error).toMatchObject({ status: 401, message: 'Invalid email or password' })
  })

  it('leaves the handler alone on any other error status', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    server.use(http.get('/api/v1/sites', () => errorResponse(403, 'forbidden', 'Forbidden')))

    await rejection(api.GET('/api/v1/sites'))

    expect(handler).not.toHaveBeenCalled()
  })
})

describe('a session that ends', () => {
  it('sends a visitor without a session to /login with the page as redirect', async () => {
    server.use(meHandler(null))

    const { router } = renderApp('/sites')

    expect(await screen.findByRole('button', { name: 'Log in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(router.state.location.search).toEqual({ redirect: '/sites' })
    // The login page replaces /sites: Back leaves it instead of coming back to it
    expect(router.history.length).toBe(1)
  })

  it('on a 401 mid-session clears the cache and goes to /login with the current page as redirect', async () => {
    server.use(
      // The guard's first /me succeeds; the session then ends, as a logout in another tab does
      http.get('/api/v1/me', () => HttpResponse.json(makeMe()), { once: true }),
      meHandler(null),
      ...sitesHandlers([makeSite({ id: 1, domain: 'alpha.example' })]),
      http.get('/api/v1/sites/:siteId/stats/aggregate', () => unauthorized()),
    )

    const { router, queryClient } = renderApp('/sites')

    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/login')
    })
    expect(router.state.location.search).toEqual({ redirect: '/sites' })
    expect(queryClient.getQueryData(['sites'])).toBeUndefined()
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeInTheDocument()
  })
})
