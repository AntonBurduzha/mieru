import { ApiError } from './errors'

/**
 * The body of a successful call. The client's middleware throws an ApiError for any
 * non-2xx answer, so a missing body here means a 2xx answer without one.
 */
export async function data<T>(call: Promise<{ data?: T; response: Response }>): Promise<T> {
  const { data: body, response } = await call
  if (body === undefined) {
    throw new ApiError({
      status: response.status,
      code: 'empty_response',
      message: 'The API answered without a body',
      requestId: response.headers.get('X-Request-Id'),
    })
  }
  return body
}
