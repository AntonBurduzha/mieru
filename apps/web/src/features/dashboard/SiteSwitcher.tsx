import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { CheckIcon, ChevronsUpDownIcon } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { sitesQuery } from '@/features/sites'

/** A menu of the user's sites, each linked to its dashboard, with the current one marked. */
export function SiteSwitcher({ siteId }: { siteId: number }) {
  const sites = useQuery(sitesQuery)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label="Switch site">
          <ChevronsUpDownIcon aria-hidden />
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
  )
}
