import { Link } from '@tanstack/react-router';

import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

// A <div>: the shell or the root wraps it in a <main>
export function NotFound() {
  useDocumentTitle('Not found');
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
  );
}
