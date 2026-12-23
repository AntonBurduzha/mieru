import type { Site } from '@/entities/site';

import { DateRangePicker, type PeriodChoice } from './DateRangePicker';
import { RealtimeBadge } from './RealtimeBadge';
import { SiteSwitcher } from './SiteSwitcher';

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
    <header className="flex flex-wrap items-center gap-x-2 gap-y-3">
      <div className="mr-auto flex min-w-0 items-center gap-1">
        <h1 className="text-2xl font-semibold break-all" tabIndex={-1}>
          {site.domain}
        </h1>
        <SiteSwitcher siteId={site.id} />
      </div>
      <RealtimeBadge siteId={site.id} />
      <DateRangePicker value={period} timezone={site.timezone} onChange={onPeriodChange} />
    </header>
  );
}
