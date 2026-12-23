import './styles.css';

import { QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from '@tanstack/react-router';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { setUnauthorizedHandler } from '@/shared/api';
import { createQueryClient } from '@/shared/lib/queryClient';
import { createAppRouter, sessionExpired } from '@/app/router';

const queryClient = createQueryClient();
const router = createAppRouter({ queryClient });
setUnauthorizedHandler(() => {
  sessionExpired(router);
});

const root = document.getElementById('root');
if (root === null) throw new Error('index.html has no #root');
createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
