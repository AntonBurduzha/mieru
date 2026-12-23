import { useSuspenseQuery } from '@tanstack/react-query';
import { Link, useNavigate } from '@tanstack/react-router';

import { meQuery } from '@/entities/session';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

import { AddSiteForm } from './AddSiteForm';

export function NewSitePage() {
  useDocumentTitle('Add a site');
  const { data: me } = useSuspenseQuery(meQuery);
  const navigate = useNavigate();
  return (
    // Centred between the header and the footer: the padding evens out main's (16 px top, 40 bottom)
    <div className="mx-auto my-auto w-full max-w-100 pt-9 pb-3">
      <div className="text-center">
        <h1 className="text-2xl font-semibold tracking-[-0.02em]">Add a site</h1>
        <p className="mt-1.5 text-balance text-muted-foreground">
          Mieru starts counting once the snippet is on your site.
        </p>
      </div>
      <div className="mt-7 rounded-lg border bg-card p-6">
        {me.email_verified ? (
          <AddSiteForm
            onCreated={(site) => {
              void navigate({ to: '/sites/$siteId', params: { siteId: site.id } });
            }}
          />
        ) : (
          // The API refuses an unverified user (403); the banner above says how to verify
          <p className="text-center text-muted-foreground">Verify your email to add a site</p>
        )}
      </div>
      <p className="mt-5 text-center text-[13px]">
        <Link
          to="/sites"
          className="font-medium text-primary-text underline-offset-3 hover:underline"
        >
          Cancel
        </Link>
      </p>
    </div>
  );
}
