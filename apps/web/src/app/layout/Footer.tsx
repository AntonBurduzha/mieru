import { useState } from 'react';

import { LogoMark } from '@/app/layout/Logo';
import { ShellSlotTarget } from '@/shared/ui/ShellSlot';

// No links yet: Docs, Privacy, Terms and Contact come with the landing page
export function Footer() {
  const [year] = useState(() => new Date().getFullYear());
  return (
    <footer className="border-t">
      <div className="mx-auto flex w-full max-w-324 flex-wrap items-center justify-between gap-x-5 gap-y-2 px-3 pt-4 pb-5 text-[12.5px] text-muted-foreground sm:px-6 lg:px-8">
        <span className="inline-flex items-center gap-2">
          <LogoMark className="size-4 text-foreground" />© {year} Mieru
        </span>
        <ShellSlotTarget name="footer-end" className="font-mono text-xs" />
      </div>
    </footer>
  );
}
