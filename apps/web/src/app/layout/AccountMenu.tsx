import { useSuspenseQuery } from '@tanstack/react-query';
import { Link, useLocation } from '@tanstack/react-router';
import { CircleUser } from 'lucide-react';
import { useRef } from 'react';

import { meQuery } from '@/entities/session';
import { useLogout } from '@/features/logout';
import { Button } from '@/shared/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/shared/ui/dropdown-menu';

// The design shows the email as text beside the header's controls, on pages with nothing of
// their own there: AppShell hides it from 640 px down and after a page's header-end content
export function AccountEmail({ className }: { className: string }) {
  const { data: me } = useSuspenseQuery(meQuery);
  return <span className={className}>{me.email}</span>;
}

export function AccountMenu() {
  const { data: me } = useSuspenseQuery(meQuery);
  const logout = useLogout();
  const { pathname } = useLocation();
  // Settings opens another page, whose <h1> takes focus: the menu mustn't give focus back to
  // its button as it closes. Escape, or Settings chosen on /settings, still give it back
  const navigating = useRef(false);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account" className="text-muted-foreground">
          <CircleUser aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className="max-w-72"
        onCloseAutoFocus={(event) => {
          if (navigating.current) event.preventDefault();
          navigating.current = false;
        }}
      >
        <DropdownMenuLabel className="truncate font-normal text-muted-foreground">
          {me.email}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          asChild
          onSelect={() => {
            navigating.current = pathname !== '/settings';
          }}
        >
          <Link to="/settings">Settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={logout.isPending}
          onSelect={() => {
            logout.mutate();
          }}
        >
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
