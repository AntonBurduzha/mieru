import { readFileSync } from 'node:fs';

import { expect, type Page, test } from '@playwright/test';

import { readCsp } from '../scripts/caddy-csp.mjs';
import { standUp } from './stand';

// The CSP has one source, Caddy's config: preview must send the same value as production
const CSP = readCsp(readFileSync(new URL('../../../ops/caddy/Caddyfile', import.meta.url), 'utf8'));

// Sign-up, seeding and a few views: more than Playwright's default 30 s
test.describe.configure({ timeout: 120_000 });

/**
 * Every CSP violation on every document `page` loads, as "<directive> <blocked URI>". The
 * listener is an init script, so it is in place before any of the page's own code runs, and the
 * exposed function hands each event to the test across full loads.
 */
async function recordViolations(page: Page): Promise<string[]> {
  const violations: string[] = [];
  await page.exposeFunction('reportCspViolation', (violation: string) => {
    violations.push(violation);
  });
  await page.addInitScript(() => {
    const report = (window as unknown as { reportCspViolation: (v: string) => void })
      .reportCspViolation;
    document.addEventListener(
      'securitypolicyviolation',
      (event) => {
        report(`${event.effectiveDirective} ${event.blockedURI} (${event.documentURI})`);
      },
      { capture: true },
    );
  });
  return violations;
}

/** The font families `document.fonts` holds as loaded, without CSS quotes. */
function loadedFonts(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    Array.from(document.fonts)
      .filter((face) => face.status === 'loaded')
      .map((face) => face.family.replace(/^["']|["']$/g, '')),
  );
}

test("csp: preview sends the Caddyfile's Content-Security-Policy", async ({ page }) => {
  for (const path of ['/login', '/sites']) {
    const response = await page.goto(path);
    expect(response, path).not.toBeNull();
    expect(response?.headers()['content-security-policy'], path).toBe(CSP);
  }
});

test('csp: login, the sites page and a dashboard break no CSP rule and load both fonts', async ({
  page,
}) => {
  const violations = await recordViolations(page);

  // Login through the form, which lands on the sites page ("No sites yet"), then a seeded site
  const { siteId, domain } = await standUp(page, 'csp');

  // The sites page with the site, then its dashboard by the link
  await page.goto('/sites');
  await expect(page.getByRole('heading', { level: 1, name: 'Sites' })).toBeVisible();
  await page.getByRole('link', { name: domain }).click();
  await expect(page).toHaveURL((url) => url.pathname === `/sites/${String(siteId)}`);
  await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible();
  await expect(
    page
      .getByRole('group', { name: /Unique visitors chart/ })
      .locator('svg path')
      .first(),
  ).toBeVisible();

  // A full load of the dashboard too, where its chunks, styles and fonts come fresh
  await page.reload();
  await expect(page.getByRole('heading', { level: 1, name: domain })).toBeVisible();
  await expect(
    page
      .getByRole('group', { name: /Unique visitors chart/ })
      .locator('svg path')
      .first(),
  ).toBeVisible();

  // Geist and Geist Mono (the logo and footer use the mono face on every page)
  await expect
    .poll(() => loadedFonts(page), { timeout: 10_000 })
    .toEqual(expect.arrayContaining(['Geist', 'Geist Mono']));

  expect(violations).toEqual([]);
});
