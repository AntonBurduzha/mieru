import { useSuspenseQuery } from '@tanstack/react-query';

import { meQuery } from '../api/queries';

export function UnverifiedBanner() {
  const { data: me } = useSuspenseQuery(meQuery);
  if (me.email_verified) return null;
  return (
    <div role="status" className="border-b bg-warning px-4 py-2 text-sm text-warning-foreground">
      <p className="mx-auto max-w-5xl">
        Verify your email to add sites: open the link we sent to{' '}
        <span className="font-medium break-all">{me.email}</span>.
      </p>
    </div>
  );
}
