import { type UseQueryResult, useQuery, useSuspenseQuery } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { ChevronRight, CodeXml, Globe } from 'lucide-react';

import { Change, type Site, sitesQuery, verifyQuery } from '@/entities/site';
import { formatCompact, formatNumber } from '@/shared/lib/format';
import { Button } from '@/shared/ui/button';
import { ShellSlot } from '@/shared/ui/ShellSlot';
import { Sparkline } from '@/shared/ui/Sparkline';

import { type SiteSummary, siteSummaryQuery, siteTrendQuery } from '../api/queries';

export function SitesList() {
  const { data: sites } = useSuspenseQuery(sitesQuery);
  if (sites.length === 0) {
    return (
      <div className="rounded-lg border border-dashed p-8 text-center">
        <p className="font-medium">No sites yet</p>
        <p className="mt-1 text-sm text-muted-foreground">
          Sites you add or are invited to appear here.
        </p>
        <Button asChild variant="outline" className="mt-4">
          <Link to="/sites/new">Add a site</Link>
        </Button>
      </div>
    );
  }
  return (
    <>
      <div className="overflow-hidden rounded-lg border bg-card">
        <table className="w-full table-fixed border-collapse">
          <thead>
            <tr className="h-9 border-b text-left">
              <th scope="col" className="pr-2 pl-4 label-caps">
                Site
              </th>
              <th scope="col" className="w-26 px-2 label-caps max-sm:hidden">
                Trend
              </th>
              <th scope="col" className="w-20 px-2 text-right label-caps">
                Visitors
              </th>
              <th scope="col" className="w-18 px-2 text-right label-caps max-sm:pr-4">
                Change
              </th>
              <td className="w-10 max-sm:hidden" />
            </tr>
          </thead>
          <tbody>
            {sites.map((site) => (
              <SiteRow key={site.id} site={site} />
            ))}
          </tbody>
        </table>
      </div>
      {sites.map((site) => (
        <WaitingCallout key={site.id} site={site} />
      ))}
      <ShellSlot name="footer-end">
        <span className="font-sans text-[12.5px]">
          {sites.length === 1 ? '1 site' : `${String(sites.length)} sites`} · each counted in its
          own timezone
        </span>
      </ShellSlot>
    </>
  );
}

// A site with no visitors in 30 days asks once whether its snippet ever sent an event; no
// polling here, the site's own page does that while its owner installs the snippet
function useWaiting(siteId: number, summary: UseQueryResult<SiteSummary>): boolean {
  const verify = useQuery({
    ...verifyQuery(siteId),
    enabled: summary.data?.visitors === 0,
    refetchInterval: false,
    staleTime: 30_000,
  });
  return verify.data === false;
}

// Its own queries per row, so a failure stays on its row with a retry. The domain's link
// stretches over the row, so a press anywhere on it opens the dashboard
function SiteRow({ site }: { site: Site }) {
  const summary = useQuery(siteSummaryQuery(site.id));
  const trend = useQuery(siteTrendQuery(site.id));
  const waiting = useWaiting(site.id, summary);
  const change = summary.data?.change ?? null;
  // The link covers the row, so the exact count's hover title sits on it, not only on the number
  const exact =
    summary.data === undefined || summary.isError || waiting
      ? undefined
      : `${formatNumber(summary.data.visitors)} visitors in the last 30 days`;
  return (
    <tr className="relative h-15 border-t first:border-t-0 hover:bg-accent">
      <td className="pr-2 pl-4">
        <span className="flex min-w-0 items-center gap-4">
          {waiting ? (
            <span className="inline-flex size-6 flex-none items-center justify-center rounded-md border border-dashed border-muted-foreground text-muted-foreground">
              <Globe className="size-3.5" aria-hidden />
            </span>
          ) : (
            <span
              className="inline-flex size-6 flex-none items-center justify-center rounded-md bg-tint text-xs font-semibold text-primary-text"
              aria-hidden
            >
              {site.domain.charAt(0).toUpperCase()}
            </span>
          )}
          <Link
            to="/sites/$siteId"
            params={{ siteId: site.id }}
            title={exact}
            className="min-w-0 truncate font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring"
          >
            {site.domain}
          </Link>
        </span>
      </td>
      <td className="px-2 max-sm:hidden">
        {!waiting && trend.data && (
          <Sparkline
            values={trend.data}
            width={88}
            height={24}
            className={change !== null && change < 0 ? 'stroke-chart-2' : 'stroke-chart-1'}
          />
        )}
      </td>
      {summary.isError ? (
        <td colSpan={2} className="px-2 max-sm:pr-4">
          <span className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
            Visitors unavailable
            {/* Above the row's link, so it takes its own press */}
            <Button
              variant="outline"
              size="sm"
              className="relative"
              disabled={summary.isFetching}
              onClick={() => {
                void summary.refetch();
                if (trend.isError) void trend.refetch();
              }}
            >
              Retry
            </Button>
          </span>
        </td>
      ) : waiting ? (
        <td colSpan={2} className="px-2 max-sm:pr-4">
          {/* Runs left into the empty trend cell on wide screens, wraps on a phone */}
          <span className="flex items-center justify-end gap-2 text-right text-[13px] text-muted-foreground sm:whitespace-nowrap">
            <span
              className="size-1.75 flex-none rounded-full border-[1.5px] border-dashed border-muted-foreground"
              aria-hidden
            />
            Waiting for the first event
          </span>
        </td>
      ) : (
        <>
          <td className="px-2 text-right font-mono tabular-nums">
            {summary.data === undefined ? (
              <span className="ml-auto block h-5 w-12 animate-pulse rounded bg-muted" aria-hidden />
            ) : (
              <abbr title={formatNumber(summary.data.visitors)} className="no-underline">
                {formatCompact(summary.data.visitors)}
              </abbr>
            )}
          </td>
          <td className="px-2 text-right max-sm:pr-4">
            {change !== null && <Change metric="visitors" change={change} />}
          </td>
        </>
      )}
      <td className="pr-4 pl-2 max-sm:hidden">
        <ChevronRight className="ml-auto size-4 text-muted-foreground" aria-hidden />
      </td>
    </tr>
  );
}

// Under the table, one per site that has never sent an event
function WaitingCallout({ site }: { site: Site }) {
  const summary = useQuery(siteSummaryQuery(site.id));
  if (!useWaiting(site.id, summary)) return null;
  return (
    <div className="flex flex-wrap items-center gap-3.5 rounded-lg border border-dashed px-4 py-3.5">
      <span className="inline-flex size-8 flex-none items-center justify-center rounded-md border bg-card text-muted-foreground">
        <CodeXml className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="font-medium break-words">{site.domain} hasn't sent an event yet</p>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          Add the snippet to the site's <code className="font-mono text-xs">&lt;head&gt;</code>,
          then open a page.
        </p>
      </div>
      <Button asChild variant="outline">
        <Link to="/sites/$siteId" params={{ siteId: site.id }}>
          Install the snippet
        </Link>
      </Button>
    </div>
  );
}
