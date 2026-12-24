import { Link } from '@tanstack/react-router';
import { Plus } from 'lucide-react';

import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';
import { Button } from '@/shared/ui/button';

import { SitesList } from './SitesList';

export function SitesPage() {
  useDocumentTitle('Sites');
  return (
    <div className="flex flex-col gap-5 pt-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-[-0.02em]">Sites</h1>
          <p className="mt-1 text-muted-foreground">Visitors in the last 30 days</p>
        </div>
        <Button asChild>
          <Link to="/sites/new">
            <Plus aria-hidden />
            Add a site
          </Link>
        </Button>
      </div>
      <SitesList />
    </div>
  );
}
