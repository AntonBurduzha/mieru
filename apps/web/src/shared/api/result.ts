import { ApiError } from './errors';

// The middleware throws on any non-2xx, so a missing body here is a 2xx answer without one
export async function data<T>(call: Promise<{ data?: T; response: Response }>): Promise<T> {
  const { data: body, response } = await call;
  if (body === undefined) {
    throw new ApiError({
      status: response.status,
      code: 'empty_response',
      message: 'The API answered without a body',
      requestId: response.headers.get('X-Request-Id'),
    });
  }
  return body;
}
