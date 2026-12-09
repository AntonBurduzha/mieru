import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'

import { api } from '@/api/client'
import { data } from '@/api/result'
import type { components } from '@/api/schema'

export type Me = components['schemas']['Me']
type Credentials = components['schemas']['LoginRequest']

/** The logged-in user; a 401 means no session. */
export const meQuery = queryOptions({
  queryKey: ['me'],
  queryFn: ({ signal }) => data(api.GET('/api/v1/me', { signal })),
  staleTime: 5 * 60_000,
})

/** Logs in; the answer is the /me body, so it fills the ['me'] cache. */
export function useLogin() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: Credentials) => data(api.POST('/api/v1/auth/login', { body })),
    onSuccess: (me) => {
      queryClient.setQueryData(meQuery.queryKey, me)
    },
  })
}

/** Registers; the API answers the same for a new and a known email. */
export function useRegister() {
  return useMutation({
    mutationFn: (body: Credentials) => data(api.POST('/api/v1/auth/register', { body })),
  })
}

/** Verifies the email of the link's token. Every older session ends, so the cache goes too. */
export function useVerifyEmail() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (token: string) => data(api.POST('/api/v1/auth/verify-email', { body: { token } })),
    onSuccess: () => {
      queryClient.clear()
    },
  })
}
