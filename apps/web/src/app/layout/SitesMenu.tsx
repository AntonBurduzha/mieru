import { useQuery } from '@tanstack/react-query';
import { Link, useMatches } from '@tanstack/react-router';
import { ChevronDownIcon } from 'lucide-react';

import { sitesQuery } from '@/entities/site';
import { Button } from '@/shared/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/shared/ui/dropdown-menu';
import { useShellSlotFilled } from '@/shared/ui/ShellSlot';

/**
 * "/ All sites ▾" after the logo: a menu of the user's sites, on the pages with no crumb of their
 * own. The sites list is "All sites" itself; the dashboard puts its domain and switcher into
 * header-start, while the install guide on the same URL puts nothing there and keeps the menu.
 */
export function SitesMenu() {
  const onSitesList = useMatches({
    select: (matches) => matches.some(({ routeId }) => routeId === '/_app/sites/'),
  });
  const pageCrumb = useShellSlotFilled('header-start');
  const sites = useQuery(sitesQuery);
  if (onSitesList || pageCrumb) return null;
  return (
    <>
      <span aria-hidden className="hidden text-xl leading-none font-light text-border sm:inline">
        /
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            className="h-7.5 gap-0.5 pr-1 pl-1.5 text-[15px] font-semibold tracking-[-0.01em]"
          >
            All sites
            <ChevronDownIcon aria-hidden className="text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="max-w-[calc(100vw-2rem)] min-w-56">
          {sites.data === undefined ? (
            <DropdownMenuItem disabled>
              {sites.isError ? "Couldn't load your sites" : 'Loading sites…'}
            </DropdownMenuItem>
          ) : (
            sites.data.map((site) => (
              <DropdownMenuItem key={site.id} asChild>
                <Link to="/sites/$siteId" params={{ siteId: site.id }} className="break-all">
                  {site.domain}
                </Link>
              </DropdownMenuItem>
            ))
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link to="/sites">All sites</Link>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}
