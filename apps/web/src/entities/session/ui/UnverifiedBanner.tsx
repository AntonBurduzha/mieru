import { useSuspenseQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import { meQuery } from '../api/queries';

export function UnverifiedBanner({ action }: { action?: ReactNode }) {
  const { data: me } = useSuspenseQuery(meQuery);
  if (me.email_verified) return null;
  return (
    <div role="status" className="border-b bg-accent py-2 text-sm text-foreground">
      <p className="mx-auto max-w-324 px-3 sm:px-6 lg:px-8">
        Verify your email to add sites: open the link we sent to{' '}
        <span className="font-medium break-all">{me.email}</span>. {action}
      </p>
    </div>
  );
}
