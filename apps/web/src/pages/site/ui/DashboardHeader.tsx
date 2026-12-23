import type { Site } from '@/entities/site';
import { ShellSlot } from '@/shared/ui/ShellSlot';

import { DateRangePicker, type PeriodChoice } from './DateRangePicker';
import { RealtimeBadge } from './RealtimeBadge';
import { SiteSwitcher } from './SiteSwitcher';

// The dashboard's part of the app header: the domain, switcher and badge after the logo, the
// picker before the theme toggle
export function DashboardHeader({
  site,
  period,
  onPeriodChange,
}: {
  site: Site;
  period: PeriodChoice;
  onPeriodChange: (choice: PeriodChoice) => void;
}) {
  return (
    <>
      <ShellSlot name="header-start">
        <span aria-hidden className="hidden text-xl leading-none font-light text-border sm:inline">
          /
        </span>
        <div className="flex min-w-0 items-center gap-0.5">
          <h1 className="text-[15px] font-semibold tracking-[-0.01em] break-all" tabIndex={-1}>
            {site.domain}
          </h1>
          <SiteSwitcher siteId={site.id} />
        </div>
        <RealtimeBadge siteId={site.id} />
      </ShellSlot>
      <ShellSlot name="header-end">
        <DateRangePicker value={period} timezone={site.timezone} onChange={onPeriodChange} />
      </ShellSlot>
    </>
  );
}
