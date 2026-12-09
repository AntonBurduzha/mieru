import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
// Here, not in queries.ts: queries.ts is in the entry chunk (the guard reads meQuery), and
// only the logged-in pages, which load lazily, need sonner
import { toast } from 'sonner'

import { api } from '@/api/client'

import { formMessage } from './formErrors'

/**
 * Logs out, empties the cache so nothing of the user stays, and goes to /login. A failure
 * says so: the session is still open, which matters most on a shared computer.
 */
export function useLogout() {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  return useMutation({
    mutationFn: async () => {
      await api.POST('/api/v1/auth/logout')
    },
    onSuccess: async () => {
      queryClient.clear()
      await navigate({ to: '/login' })
    },
    onError: (error) => {
      toast.error(`Couldn't log out. ${formMessage(error)}`)
    },
  })
}
