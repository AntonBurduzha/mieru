import { useSuspenseQuery } from '@tanstack/react-query';

import { meQuery } from '@/entities/session';
import { useLogout } from '@/features/logout';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';
import { Button } from '@/shared/ui/button';

export function SettingsPage() {
  useDocumentTitle('Settings');
  const { data: me } = useSuspenseQuery(meQuery);
  const logout = useLogout();
  return (
    <div className="flex max-w-xl flex-col gap-6 pt-4">
      <h1 className="text-2xl font-semibold tracking-[-0.02em]">Settings</h1>
      <section aria-labelledby="account" className="flex flex-col gap-2">
        <h2 id="account" className="text-lg font-medium">
          Account
        </h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted-foreground">Email</dt>
          <dd className="break-all">{me.email}</dd>
          <dt className="text-muted-foreground">Status</dt>
          <dd>{me.email_verified ? 'Verified' : 'Not verified yet'}</dd>
        </dl>
      </section>
      <div>
        <Button
          variant="outline"
          disabled={logout.isPending}
          onClick={() => {
            logout.mutate();
          }}
        >
          Log out
        </Button>
      </div>
    </div>
  );
}
