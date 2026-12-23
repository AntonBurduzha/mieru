import { useQuery } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { CheckIcon, ChevronDownIcon } from 'lucide-react';

import { sitesQuery } from '@/entities/site';
import { Button } from '@/shared/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/shared/ui/dropdown-menu';

export function SiteSwitcher({ siteId }: { siteId: number }) {
  const sites = useQuery(sitesQuery);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Switch site"
          className="text-muted-foreground"
        >
          <ChevronDownIcon aria-hidden />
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
                {site.id === siteId && <CheckIcon className="ml-auto" aria-hidden />}
              </Link>
            </DropdownMenuItem>
          ))
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link to="/sites" activeOptions={{ exact: true }}>
            All sites
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
