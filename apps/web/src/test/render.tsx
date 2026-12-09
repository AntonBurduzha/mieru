import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, RouterProvider } from '@tanstack/react-router'
import { render } from '@testing-library/react'
import { userEvent } from '@testing-library/user-event'

import { setUnauthorizedHandler } from '@/api/client'
import { createAppRouter, sessionExpired } from '@/router'

/** A fresh cache per test, with no retries: a failure shows at once instead of after backoff. */
export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
}

/**
 * Renders the whole app at `path` (`/login?redirect=%2Fsites`), on the app's own router with a
 * memory history, and wires the 401 handler the way main.tsx does. Returns the router, so a
 * test can read where the app went, the query client, and a user-event instance.
 */
export function renderApp(path: string) {
  const queryClient = createTestQueryClient()
  const history = createMemoryHistory({ initialEntries: [path] })
  const router = createAppRouter({ queryClient, history })
  setUnauthorizedHandler(() => {
    sessionExpired(router)
  })
  const user = userEvent.setup()
  const view = render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { ...view, router, queryClient, user }
}
