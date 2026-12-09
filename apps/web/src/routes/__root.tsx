import type { QueryClient } from '@tanstack/react-query'
import { createRootRouteWithContext, Outlet } from '@tanstack/react-router'
import { useEffect } from 'react'

import { ErrorState } from '@/components/ErrorState'
import { NotFound } from '@/components/NotFound'
import { useFocusHeadingOnNavigation } from '@/lib/useFocusHeadingOnNavigation'

export interface RouterContext {
  queryClient: QueryClient
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: Root,
  errorComponent: ({ error }) => <ErrorState error={error} />,
  notFoundComponent: () => (
    <main className="px-4 py-8">
      <NotFound />
    </main>
  ),
})

function Root() {
  useFocusHeadingOnNavigation()
  useReloadOnMissingChunk()
  return <Outlet />
}

const RELOADED = 'mieru-chunk-reload'

/**
 * A lazy chunk that is gone (a deploy removed it from under an open tab): reload once to get
 * the new build. The flag stops a loop when the new build fails the same way; it is cleared
 * once a page has stayed up for a while.
 */
function useReloadOnMissingChunk() {
  useEffect(() => {
    const onPreloadError = (event: Event) => {
      if (sessionStorage.getItem(RELOADED) !== null) return
      sessionStorage.setItem(RELOADED, '1')
      event.preventDefault()
      window.location.reload()
    }
    window.addEventListener('vite:preloadError', onPreloadError)
    const settled = window.setTimeout(() => {
      sessionStorage.removeItem(RELOADED)
    }, 10_000)
    return () => {
      window.removeEventListener('vite:preloadError', onPreloadError)
      window.clearTimeout(settled)
    }
  }, [])
}
