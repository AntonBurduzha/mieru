import type { ReactNode } from 'react';

import { Footer } from '@/app/layout/Footer';
import { Logo } from '@/app/layout/Logo';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

export function AuthLayout({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  useDocumentTitle(title);
  return (
    <div className="flex min-h-svh flex-col bg-card">
      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-10">
        <div className="w-full max-w-90">
          <div className="flex flex-col items-center gap-7 text-center">
            <Logo large />
            <div>
              <h1 className="text-2xl font-semibold tracking-[-0.02em]">{title}</h1>
              {description !== undefined && (
                <p className="mt-1.5 text-muted-foreground">{description}</p>
              )}
            </div>
          </div>
          <div className="mt-7">{children}</div>
        </div>
      </main>
      <Footer />
    </div>
  );
}
