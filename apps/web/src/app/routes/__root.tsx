import type { QueryClient } from '@tanstack/react-query';
import {
  createRootRouteWithContext,
  type ErrorComponentProps,
  Outlet,
  useRouter,
} from '@tanstack/react-router';
import { useCallback, useEffect } from 'react';

import { ErrorState } from '@/app/layout/ErrorState';
import { isLoadingFaro, reportError, startFaro } from '@/shared/lib/faro';
import { useFocusHeadingOnNavigation } from '@/shared/lib/useFocusHeadingOnNavigation';
import { NotFound } from '@/shared/ui/NotFound';

export interface RouterContext {
  queryClient: QueryClient;
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: Root,
  errorComponent: RootError,
  notFoundComponent: () => (
    <main className="px-4 py-8">
      <NotFound />
    </main>
  ),
});

function Root() {
  useFocusHeadingOnNavigation();
  useReloadOnMissingChunk();
  useStartFaro();
  return <Outlet />;
}

// Renders in Root's place, so a failed first load never ran Root's effect: start Faro here too
function RootError({ error }: ErrorComponentProps) {
  const reportAfterStart = useCallback(() => {
    reportError(error);
  }, [error]);
  useStartFaro(reportAfterStart);
  useEffect(() => {
    reportError(error);
  }, [error]);
  return <ErrorState error={error} />;
}

// When idle, so Faro never competes with the page; Safari has no requestIdleCallback
function useStartFaro(onStarted?: () => void) {
  const router = useRouter();
  useEffect(() => {
    const start = () => {
      void startFaro(router).then(onStarted);
    };
    if ('requestIdleCallback' in window) {
      const idle = window.requestIdleCallback(start, { timeout: 5_000 });
      return () => {
        window.cancelIdleCallback(idle);
      };
    }
    // window is narrowed to never here, as its type always has requestIdleCallback
    const timer = setTimeout(start, 2_000);
    return () => {
      clearTimeout(timer);
    };
  }, [router, onStarted]);
}

const RELOADED = 'mieru-chunk-reload';

// A deploy removed a lazy chunk from under an open tab: reload once for the new build. The flag
// stops a loop when the new build fails the same way; it clears once a page has stayed up
function useReloadOnMissingChunk() {
  useEffect(() => {
    const onPreloadError = (event: Event) => {
      if (isLoadingFaro()) return;
      if (sessionStorage.getItem(RELOADED) !== null) return;
      sessionStorage.setItem(RELOADED, '1');
      event.preventDefault();
      window.location.reload();
    };
    window.addEventListener('vite:preloadError', onPreloadError);
    const settled = window.setTimeout(() => {
      sessionStorage.removeItem(RELOADED);
    }, 10_000);
    return () => {
      window.removeEventListener('vite:preloadError', onPreloadError);
      window.clearTimeout(settled);
    };
  }, []);
}
