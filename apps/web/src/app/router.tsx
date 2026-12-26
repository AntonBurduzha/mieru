import type { QueryClient } from '@tanstack/react-query';
import { createRouter, type RouterHistory } from '@tanstack/react-router';

import { routeTree } from './routeTree.gen';

export function createAppRouter({
  queryClient,
  history,
}: {
  queryClient: QueryClient;
  history?: RouterHistory;
}) {
  return createRouter({
    routeTree,
    history,
    context: { queryClient },
    defaultPreload: 'intent',
    // The query cache decides what is fresh, so the router always asks it
    defaultPreloadStaleTime: 0,
    scrollRestoration: true,
  });
}

export type AppRouter = ReturnType<typeof createAppRouter>;

declare module '@tanstack/react-router' {
  interface Register {
    router: AppRouter;
  }
}

// Pages that need no session: a 401 there is no reason to go anywhere
const PUBLIC_PATHS = new Set([
  '/login',
  '/register',
  '/verify-email',
  '/forgot-password',
  '/reset-password',
]);

// The session ended elsewhere (another tab's logout, expiry): nothing of it stays cached
export function sessionExpired(router: AppRouter): void {
  const { pathname, href } = router.state.location;
  if (PUBLIC_PATHS.has(pathname)) return;
  router.options.context.queryClient.clear();
  // Replace, not push: on a page load the guard's redirect replaces the entry too, and Back
  // must leave the login page rather than reopen the page that sent the user there
  void router.navigate({ to: '/login', search: { redirect: href }, replace: true });
}
