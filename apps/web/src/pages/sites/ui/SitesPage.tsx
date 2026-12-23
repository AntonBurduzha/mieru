import { Link } from '@tanstack/react-router';

import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';
import { Button } from '@/shared/ui/button';

import { SitesList } from './SitesList';

export function SitesPage() {
  useDocumentTitle('Sites');
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Sites</h1>
        <Button asChild>
          <Link to="/sites/new">Add a site</Link>
        </Button>
      </div>
      <SitesList />
    </div>
  );
}
