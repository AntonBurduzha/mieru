import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'

import { AccountMenu } from '@/components/AccountMenu'
import { ThemeToggle } from '@/components/ThemeToggle'
import { Toaster } from '@/components/Toaster'
import { UnverifiedBanner } from '@/features/auth'

/** Every logged-in page: the header (home, theme, account), the banner, then the page. */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col">
      <header className="border-b">
        <div className="mx-auto flex h-14 w-full max-w-5xl items-center gap-2 px-4">
          <Link to="/" className="mr-auto rounded-md text-lg font-semibold tracking-tight">
            Mieru
          </Link>
          <ThemeToggle />
          <AccountMenu />
        </div>
      </header>
      <UnverifiedBanner />
      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8">{children}</main>
      <Toaster />
    </div>
  )
}
