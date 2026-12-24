import { expect, type Locator, type Page, test } from '@playwright/test';

import {
  type Aggregate,
  addSite,
  checkPage,
  expectNoAxeViolations,
  expectNoSidewaysScroll,
  standUp,
  stats,
  useTheme,
} from './stand';

// Sign-up, seeding and a few views: more than Playwright's default 30 s
test.describe.configure({ timeout: 120_000 });

/** The aggregate with `compare=previous_period`: the visitors' change, or null with no previous. */
interface ComparedAggregate extends Aggregate {
  results: Record<string, { value: number; change: number | null }>;
}

/** The table row of `domain`. */
function rowOf(page: Page, domain: string): Locator {
  return page.getByRole('row').filter({ has: page.getByRole('link', { name: domain }) });
}

for (const theme of ['light', 'dark'] as const) {
  test(`sites: the seeded site's numbers, a new site waiting and its callout (${theme} theme)`, async ({
    page,
  }) => {
    await useTheme(page, theme);
    const { siteId, domain } = await standUp(page, 'sites');
    const waiting = await addSite(page, 'waiting');

    // The numbers come from the API: visitors under 1,000, so compact is exact
    const summary = await stats<ComparedAggregate>(page, siteId, 'aggregate', {
      period: '30d',
      metrics: 'visitors',
      compare: 'previous_period',
    });
    const visitors = summary.results.visitors;
    expect(visitors?.value).toBeGreaterThan(0);
    const change = visitors?.change ?? null;

    await page.goto('/sites');
    await expect(page.getByRole('heading', { level: 1, name: 'Sites' })).toBeVisible();
    await expect(page.getByText('Visitors in the last 30 days')).toBeVisible();

    // The seeded site: its letter, visitors, change and sparkline
    const seeded = rowOf(page, domain);
    await expect(seeded.getByText(String(visitors?.value), { exact: true })).toBeVisible();
    await expect(seeded.getByText(domain.charAt(0).toUpperCase(), { exact: true })).toBeVisible();
    await expect(seeded.locator('polyline')).toBeVisible();
    if (change === null) {
      // 30 days of the 20-day seed have no previous period
      await expect(seeded).not.toContainText('previous period');
    } else {
      await expect(seeded.getByText(`${String(Math.abs(change))}%`, { exact: true })).toBeVisible();
      await expect(seeded).toContainText(`${change > 0 ? 'up' : 'down'} `);
    }

    // The new site: waiting, with its callout under the table
    const fresh = rowOf(page, waiting.domain);
    await expect(fresh.getByText('Waiting for the first event')).toBeVisible();
    await expect(fresh.locator('polyline')).toHaveCount(0);
    await expect(page.getByText(`${waiting.domain} hasn't sent an event yet`)).toBeVisible();
    await expect(page.getByText('Waiting for the first event')).toHaveCount(1);
    const install = page.getByRole('link', { name: 'Install the snippet' });
    await expect(install).toHaveCount(1);
    await expect(install).toHaveAttribute('href', `/sites/${String(waiting.siteId)}`);
    await expect(page.getByRole('contentinfo')).toContainText(
      '2 sites · each counted in its own timezone',
    );

    await checkPage(page, theme);

    // At 320 px the trend column hides and nothing scrolls sideways
    await expectNoSidewaysScroll(page, 320);
    await expect(seeded.locator('polyline')).toBeHidden();
    await expect(seeded.getByText(String(visitors?.value), { exact: true })).toBeVisible();
    await expectNoAxeViolations(page);

    // The whole row clicks: a press on its visitors, away from the link's own text
    await page.setViewportSize({ width: 1280, height: 800 });
    const cell = await seeded.getByText(String(visitors?.value), { exact: true }).boundingBox();
    expect(cell).not.toBeNull();
    await page.mouse.click((cell?.x ?? 0) + (cell?.width ?? 0) / 2, (cell?.y ?? 0) + 4);
    await expect(page).toHaveURL(new RegExp(`/sites/${String(siteId)}$`));
  });
}

test('sites: "Install the snippet" opens the waiting site', async ({ page }) => {
  await standUp(page, 'sites-install');
  const waiting = await addSite(page, 'waiting');

  await page.goto('/sites');
  await page.getByRole('link', { name: 'Install the snippet' }).click();

  await expect(page).toHaveURL(new RegExp(`/sites/${String(waiting.siteId)}$`));
});
