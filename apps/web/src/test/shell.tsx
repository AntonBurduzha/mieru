import { QueryClientProvider } from '@tanstack/react-query';
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from '@tanstack/react-router';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';

import { AppShell } from '@/app/layout/AppShell';
import { meQuery } from '@/entities/session';

import { makeMe, meHandler } from './handlers';
import { createTestQueryClient } from './render';
import { server } from './server';

// The real AppShell, which holds the provider and the three targets, around a page of its own
export async function renderInShell(page: ReactNode): Promise<HTMLElement> {
  server.use(meHandler(makeMe()));
  const queryClient = createTestQueryClient();
  queryClient.setQueryData(meQuery.queryKey, makeMe());
  const root = createRootRoute({ component: () => <AppShell>{page}</AppShell> });
  const index = createRoute({ getParentRoute: () => root, path: '/' });
  const router = createRouter({
    routeTree: root.addChildren([index]),
    history: createMemoryHistory({ initialEntries: ['/'] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return screen.findByRole('main');
}
