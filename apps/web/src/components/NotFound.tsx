import { Link } from '@tanstack/react-router'

import { useDocumentTitle } from '@/lib/useDocumentTitle'

/**
 * A page or a site that doesn't exist, or isn't the user's: the API answers 404 to both.
 * A <div>: inside the app it sits in the shell's <main>; the root wraps it in its own.
 */
export function NotFound() {
  useDocumentTitle('Not found')
  return (
    <div className="mx-auto flex max-w-md flex-col items-start gap-4 py-8">
      <h1 className="text-2xl font-semibold" tabIndex={-1}>
        Page not found
      </h1>
      <p className="text-muted-foreground">
        This page doesn&apos;t exist, or you don&apos;t have access to it.
      </p>
      <Link to="/sites" className="text-primary underline underline-offset-4">
        Go to your sites
      </Link>
    </div>
  )
}
