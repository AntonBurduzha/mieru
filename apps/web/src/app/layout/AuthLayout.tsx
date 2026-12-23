import type { ReactNode } from 'react';

import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

export function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  useDocumentTitle(title);
  return (
    <main className="mx-auto flex min-h-svh w-full max-w-sm flex-col justify-center gap-6 px-4 py-10">
      <p className="text-lg font-semibold tracking-tight">Mieru</p>
      <h1 className="text-2xl font-semibold">{title}</h1>
      {children}
    </main>
  );
}
