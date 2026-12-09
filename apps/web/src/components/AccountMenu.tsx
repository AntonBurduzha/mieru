import { useSuspenseQuery } from '@tanstack/react-query'
import { Link, useLocation } from '@tanstack/react-router'
import { CircleUser } from 'lucide-react'
import { useRef } from 'react'

import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { meQuery, useLogout } from '@/features/auth'

/** The user's email, their settings, and logging out. */
export function AccountMenu() {
  const { data: me } = useSuspenseQuery(meQuery)
  const logout = useLogout()
  const { pathname } = useLocation()
  // Choosing Settings opens another page, whose <h1> takes focus: the menu mustn't then
  // give focus back to its button as it closes. Escape, or Settings chosen on /settings
  // (no new page), still give it back
  const navigating = useRef(false)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account">
          <CircleUser aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className="max-w-72"
        onCloseAutoFocus={(event) => {
          if (navigating.current) event.preventDefault()
          navigating.current = false
        }}
      >
        <DropdownMenuLabel className="truncate font-normal text-muted-foreground">
          {me.email}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          asChild
          onSelect={() => {
            navigating.current = pathname !== '/settings'
          }}
        >
          <Link to="/settings">Settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={logout.isPending}
          onSelect={() => {
            logout.mutate()
          }}
        >
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
