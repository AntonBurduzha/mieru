import { useSuspenseQuery } from '@tanstack/react-query';
import { getRouteApi } from '@tanstack/react-router';
import { useState } from 'react';

import { type Site, siteQuery } from '@/entities/site';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';

import { Dashboard } from './Dashboard';
import { InstallCheck } from './InstallCheck';

// The route file imports this one; getRouteApi reads the route's types without importing it
const route = getRouteApi('/_app/sites/$siteId/');

export function SitePage() {
  const { siteId } = route.useParams();
  const { data: site } = useSuspenseQuery(siteQuery(siteId));
  const { installed } = route.useLoaderData();
  useDocumentTitle(site.domain);
  // Keyed by site: the data kept on a view change and the guide-or-dashboard choice are per site
  return <SiteView key={site.id} site={site} showGuide={installed === false} />;
}

// A green check alone doesn't swap the guide for the dashboard: "Open the dashboard" does
function SiteView({ site, showGuide }: { site: Site; showGuide: boolean }) {
  const [guide, setGuide] = useState(showGuide);
  if (guide) {
    return (
      <InstallCheck
        site={site}
        onDone={() => {
          setGuide(false);
        }}
      />
    );
  }
  return <Dashboard site={site} />;
}
