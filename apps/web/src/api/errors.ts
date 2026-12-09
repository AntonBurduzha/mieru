/** One field error of FastAPI's own 422: `loc` like `["body", "email"]`. */
export interface FieldError {
  loc: (string | number)[]
  msg: string
  type: string
}

/**
 * A failed API call: the API's error shape (`{"error": {"code", "message", "details"}}`,
 * conventions.md section 5), its status, and the request id to quote. A network failure
 * is status 0 with code `network_error`.
 */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  readonly requestId: string | null

  constructor(init: {
    status: number
    code: string
    message: string
    details?: Record<string, unknown>
    requestId?: string | null
  }) {
    super(init.message)
    this.name = 'ApiError'
    this.status = init.status
    this.code = init.code
    this.details = init.details ?? {}
    this.requestId = init.requestId ?? null
  }

  /** The `details.reason` the services send with a refusal (`too_short`, ...), if any. */
  get reason(): string | undefined {
    const reason = this.details.reason
    return typeof reason === 'string' ? reason : undefined
  }

  /** FastAPI's field errors (`details.errors`), or none. */
  get fieldErrors(): FieldError[] {
    const errors = this.details.errors
    return Array.isArray(errors) ? errors.filter(isFieldError) : []
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isFieldError(value: unknown): value is FieldError {
  return (
    isRecord(value) &&
    Array.isArray(value.loc) &&
    typeof value.msg === 'string' &&
    typeof value.type === 'string'
  )
}

/** Builds the ApiError for a non-2xx answer from its body, whatever shape the body has. */
export function errorFromResponse(response: Response, body: unknown): ApiError {
  const error = isRecord(body) && isRecord(body.error) ? body.error : {}
  return new ApiError({
    status: response.status,
    code: typeof error.code === 'string' ? error.code : `http_${response.status}`,
    message: typeof error.message === 'string' ? error.message : response.statusText,
    details: isRecord(error.details) ? error.details : {},
    requestId: response.headers.get('X-Request-Id'),
  })
}
