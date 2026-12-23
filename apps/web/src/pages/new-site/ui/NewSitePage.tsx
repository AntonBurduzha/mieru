import { useSuspenseQuery } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';

import { meQuery } from '@/entities/session';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

import { AddSiteForm } from './AddSiteForm';

export function NewSitePage() {
  useDocumentTitle('Add a site');
  const { data: me } = useSuspenseQuery(meQuery);
  const navigate = useNavigate();
  return (
    <div className="flex max-w-xl flex-col gap-6">
      <h1 className="text-2xl font-semibold">Add a site</h1>
      {me.email_verified ? (
        <AddSiteForm
          onCreated={(site) => {
            void navigate({ to: '/sites/$siteId', params: { siteId: site.id } });
          }}
        />
      ) : (
        // The API refuses an unverified user (403); the banner above says how to verify
        <p className="text-muted-foreground">Verify your email to add a site</p>
      )}
    </div>
  );
}
