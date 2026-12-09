import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'

import { isApiError } from '@/api/errors'

export const TOO_MANY_ATTEMPTS = 'Too many attempts. Try again in a minute.'

/** The message at the top of a form, for an error no field owns (frontend.md section 9). */
export function formMessage(error: unknown): string {
  if (!isApiError(error)) return 'Something went wrong. Try again.'
  if (error.status === 429) return TOO_MANY_ATTEMPTS
  if (error.code === 'network_error') return "Can't reach Mieru. Check your connection."
  return error.message
}

/**
 * Puts an API error where it belongs: FastAPI's field errors under the field the last `loc`
 * item names, a service's `details.reason` under the field `reasons` maps it to, and
 * anything else at the top of the form (`root.server`).
 */
export function showApiError<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
  reasons: Partial<Record<string, Path<T>>> = {},
): void {
  if (isApiError(error) && error.status === 422) {
    let placed = false
    for (const { loc, msg } of error.fieldErrors) {
      const field = fields.find((name) => name === loc.at(-1))
      if (field === undefined) continue
      setError(field, { type: 'server', message: msg })
      placed = true
    }
    const reasonField = error.reason === undefined ? undefined : reasons[error.reason]
    if (reasonField !== undefined) {
      setError(reasonField, { type: 'server', message: error.message })
      placed = true
    }
    if (placed) return
  }
  setError('root.server', { type: 'server', message: formMessage(error) })
}
