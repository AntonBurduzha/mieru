import { randomUUID } from 'node:crypto';

import { expect, test } from '@playwright/test';

import {
  type Aggregate,
  CARDS,
  checkPage,
  expectInside,
  expectNoSidewaysScroll,
  logInNewUser,
  seed,
  stats,
  useTheme,
  valueOf,
} from './stand';

// Sign-up, a build of the guide, a seed and a poll of up to 15 s: more than the default 30 s
test.describe.configure({ timeout: 120_000 });

for (const theme of ['light', 'dark'] as const) {
  test(`onboarding: add a site, copy its snippet, the first event turns the check green (${theme} theme)`, async ({
    page,
    context,
  }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write'], {
      origin: 'http://localhost:3000',
    });
    await useTheme(page, theme);
    // Toasts appear at once, without sonner's fade, so axe sees their colours at rest
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await logInNewUser(page, 'onboarding');

    // From the empty list to the form
    await page.getByRole('link', { name: 'Add a site', exact: true }).first().click();
    await expect(page).toHaveURL((url) => url.pathname === '/sites/new');
    await expect(page.getByRole('heading', { level: 1, name: 'Add a site' })).toBeVisible();
    await expect(page).toHaveTitle(/Add a site/);
    await checkPage(page, theme);
    await expectNoSidewaysScroll(page, 320);
    await page.setViewportSize({ width: 1280, height: 720 });

    // The form posts the domain and the timezone, then opens the new site's page
    const domain = `onboarding-${randomUUID().slice(0, 8)}.example`;
    await page.getByLabel('Domain', { exact: true }).fill(domain);
    await page.getByLabel('Timezone', { exact: true }).selectOption('Asia/Tokyo');
    await page.getByRole('button', { name: 'Add site', exact: true }).click();
    await expect(page.getByText('Site added', { exact: true })).toBeVisible();
    await expect(page).toHaveURL((url) => /^\/sites\/\d+$/.test(url.pathname));
    const siteId = Number(new URL(page.url()).pathname.split('/').at(-1));

    const answer = await page.request.get(`/api/v1/sites/${String(siteId)}`);
    expect(answer.status()).toBe(200);
    const site = (await answer.json()) as { domain: string; timezone: string; snippet: string };
    expect(site.domain).toBe(domain);
    expect(site.timezone).toBe('Asia/Tokyo');

    // The guide: the domain, the snippet exactly as the API sends it, and the wait
    await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible();
    await expect(
      page.getByRole('heading', { level: 2, name: 'Install the snippet' }),
    ).toBeVisible();
    const snippet = page.locator('pre');
    await expect(snippet).toBeVisible();
    expect(await snippet.textContent()).toBe(site.snippet);
    expect(site.snippet).toContain(domain);
    const status = page.getByRole('status').filter({ hasText: /first event/ });
    await expect(status).toHaveText('Waiting for the first event…');
    // No dashboard while it waits
    await expect(page.getByRole('button', { name: CARDS.visitors })).toHaveCount(0);
    await checkPage(page, theme);

    // 320 px wide: no sideways scroll, and "Copy snippet" puts the same text on the clipboard
    await expectNoSidewaysScroll(page, 320);
    const copy = page.getByRole('button', { name: 'Copy snippet', exact: true });
    await expectInside(copy, 320);
    await copy.click();
    await expect(page.getByText('Snippet copied', { exact: true })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(site.snippet);

    // The first event reaches ClickHouse: the check turns green within 15 s
    await seed(siteId, 1, 1);
    await expect(status).toHaveText('Installed: Mieru received the first event', {
      timeout: 15_000,
    });
    const open = page.getByRole('button', { name: 'Open the dashboard', exact: true });
    await expect(open).toBeVisible();
    await expectInside(open, 320);
    await checkPage(page, theme);

    // "Open the dashboard": the guide gives way to the cards, with the API's numbers
    await open.click();
    await expect(page.getByRole('heading', { level: 2, name: 'Install the snippet' })).toHaveCount(
      0,
    );
    const aggregate = await stats<Aggregate>(page, siteId, 'aggregate', { period: '30d' });
    expect(valueOf(aggregate, 'visitors')).toBe(1);
    for (const metric of ['visitors', 'visits', 'pageviews'] as const) {
      await expect(
        page
          .getByRole('button', { name: CARDS[metric] })
          .getByText(String(valueOf(aggregate, metric)), { exact: true }),
      ).toBeVisible();
    }
    await expect(page.getByRole('button', { name: CARDS.bounce_rate })).toBeVisible();
    await expect(page.getByRole('button', { name: CARDS.visit_duration })).toBeVisible();
  });
}
