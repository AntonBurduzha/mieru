import type { ReactNode } from 'react';

import { AccountEmail, AccountMenu } from '@/app/layout/AccountMenu';
import { Footer } from '@/app/layout/Footer';
import { Logo } from '@/app/layout/Logo';
import { SitesMenu } from '@/app/layout/SitesMenu';
import { Toaster } from '@/app/layout/Toaster';
import { UnverifiedBanner } from '@/entities/session';
import { ResendVerificationButton } from '@/features/resend-verification';
import { ThemeToggle } from '@/features/theme';
import { ShellSlotsProvider, ShellSlotTarget } from '@/shared/ui/ShellSlot';

// A page puts its own controls into the header and footer through ShellSlot. The two groups
// sit at the ends of one line, and start a line each once they wrap at phone width
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <ShellSlotsProvider>
      <div className="flex min-h-svh flex-col">
        <header className="border-b bg-card">
          <div className="mx-auto flex min-h-14 w-full max-w-324 flex-wrap items-center justify-between gap-x-4 gap-y-3 px-3 py-2.5 sm:px-6 lg:px-8">
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              <Logo />
              <SitesMenu />
              <ShellSlotTarget name="header-start" className="contents" />
            </div>
            <div className="flex min-w-0 items-center gap-2">
              <ShellSlotTarget name="header-end" className="peer contents" />
              <AccountEmail className="hidden max-w-56 truncate text-[13px] text-muted-foreground sm:peer-empty:inline" />
              <ThemeToggle />
              <AccountMenu />
            </div>
          </div>
        </header>
        <UnverifiedBanner action={<ResendVerificationButton />} />
        <main className="mx-auto flex w-full max-w-324 flex-1 flex-col px-3 pt-4 pb-10 sm:px-6 lg:px-8">
          {children}
        </main>
        <Footer />
        <Toaster />
      </div>
    </ShellSlotsProvider>
  );
}
