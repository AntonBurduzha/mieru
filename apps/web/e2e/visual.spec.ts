import { expect, type Page, test } from '@playwright/test';

import { type Theme, useTheme } from './stand';
import { DASHBOARD_PATH, FIXED_TIME, mockApi } from './visual/fixtures';

// Screenshot tests of the three pages the design covers (frontend.md "Visual design"), under the
// `visual` project (`pnpm test:visual`): the pinned Playwright image renders them and every
// /api call is answered from e2e/visual/fixtures.ts, so no api or database runs. The clock is
// fixed, the locale and the zone are the same on every machine, and nothing moves.
test.use({
  viewport: { width: 1280, height: 800 },
  locale: 'en-US',
  timezoneId: 'Europe/Berlin',
  reducedMotion: 'reduce',
});

const THEMES: readonly Theme[] = ['light', 'dark'];

type PageName = 'dashboard' | 'login' | 'add site';

const PAGES: Record<PageName, { path: string; heading: string; signedIn: boolean }> = {
  dashboard: { path: DASHBOARD_PATH, heading: 'bo-shop.example', signedIn: true },
  login: { path: '/login', heading: 'Sign in to Mieru', signedIn: false },
  'add site': { path: '/sites/new', heading: 'Add a site', signedIn: true },
};

/** Opens a page of the fixtures in `theme`, with the clock fixed; returns the calls left unmocked. */
async function open(page: Page, name: PageName, theme: Theme): Promise<string[]> {
  const { path, heading, signedIn } = PAGES[name];
  const unmocked = await mockApi(page, { signedIn });
  await page.clock.setFixedTime(FIXED_TIME);
  await useTheme(page, theme);
  await page.goto(path);
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible();
  return unmocked;
}

/** The dashboard's panels have drawn what a shot shows: rows, flags, marks and the chart. */
async function waitForDashboard(page: Page): Promise<void> {
  const sources = page.getByRole('region', { name: 'Sources', exact: true });
  await expect(sources.getByRole('button', { name: /^Add filter: / })).toHaveCount(8);
  // The chart is drawn after useParentSize's 50 ms debounce
  const chart = page.getByRole('group', { name: /Unique visitors chart/ });
  await expect(chart.locator('svg path').first()).toBeVisible();
  // The mockup shows the Browsers tab of the Devices panel
  const devices = page.getByRole('region', { name: 'Devices', exact: true });
  await devices.getByRole('tab', { name: 'Browsers', exact: true }).click();
  await expect(devices.getByRole('button', { name: /^Add filter: / })).toHaveCount(5);
  // Seven rows of countries, so seven flag files
  const countries = page.getByRole('region', { name: 'Countries', exact: true });
  await expect.poll(() => countries.locator('img').count()).toBe(7);
  // A hover or a focus ring on the tab just clicked would be in the shot
  await page.mouse.move(0, 0);
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  });
}

/** Fonts ready and every `<img>` (the flags) loaded, so a shot never catches a blank flag. */
async function settle(page: Page): Promise<void> {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForFunction(() =>
    Array.from(document.images).every((image) => image.complete && image.naturalWidth > 0),
  );
}

async function shoot(page: Page, name: PageName, theme: Theme, width: number): Promise<void> {
  const unmocked = await open(page, name, theme);
  if (name === 'dashboard') await waitForDashboard(page);
  await settle(page);
  const slug = name.replace(' ', '-');
  await expect(page).toHaveScreenshot(`${slug}-${theme}-${String(width)}.png`, {
    fullPage: true,
    animations: 'disabled',
    caret: 'hide',
  });
  expect(unmocked, 'api calls the fixtures do not answer').toEqual([]);
}

test.describe('screenshots at 1280 x 800', () => {
  for (const theme of THEMES) {
    for (const name of Object.keys(PAGES) as PageName[]) {
      test(`${name} in ${theme}`, async ({ page }) => {
        await shoot(page, name, theme, 1280);
      });
    }
  }
});

test.describe('screenshots at 390 x 844', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('dashboard in light', async ({ page }) => {
    await shoot(page, 'dashboard', 'light', 390);
  });
});

test.describe('fonts and origins', () => {
  test('Geist and Geist Mono load from the page and Geist is preloaded', async ({
    page,
    baseURL,
  }) => {
    const fontRequests: string[] = [];
    page.on('request', (request) => {
      if (request.resourceType() === 'font') fontRequests.push(request.url());
    });
    await open(page, 'dashboard', 'light');

    // check() is true for a family nothing declares, so the faces themselves must be `loaded`
    const fonts = await page.evaluate(async () => {
      await Promise.all([
        document.fonts.load('400 16px Geist'),
        document.fonts.load('400 16px "Geist Mono"'),
      ]);
      await document.fonts.ready;
      const loaded: string[] = [];
      document.fonts.forEach((face) => {
        if (face.status === 'loaded') loaded.push(face.family.replaceAll('"', ''));
      });
      return {
        loaded,
        geist: document.fonts.check('16px Geist'),
        mono: document.fonts.check('16px "Geist Mono"'),
      };
    });
    expect(fonts.geist).toBe(true);
    expect(fonts.mono).toBe(true);
    expect(fonts.loaded).toContain('Geist');
    expect(fonts.loaded).toContain('Geist Mono');

    // Both faces came from the page's own origin, as files of the build
    const origin = new URL(baseURL ?? '').origin;
    expect(fontRequests.some((url) => /geist-latin-wght-normal[^/]*\.woff2$/.test(url))).toBe(true);
    expect(fontRequests.some((url) => /geist-mono-latin-wght-normal[^/]*\.woff2$/.test(url))).toBe(
      true,
    );
    expect(fontRequests.filter((url) => new URL(url).origin !== origin)).toEqual([]);

    // index.html preloads the sans face, with `crossorigin` as a font fetch needs
    const preloads = await page.locator('link[rel="preload"][as="font"]').evaluateAll((links) =>
      links.map((link) => ({
        href: link.getAttribute('href') ?? '',
        type: link.getAttribute('type'),
        crossorigin: link.hasAttribute('crossorigin'),
      })),
    );
    const geist = preloads.find((link) => /geist-latin-wght-normal[^/]*\.woff2$/.test(link.href));
    expect(geist, 'a preload link for Geist').toBeDefined();
    expect(geist?.type).toBe('font/woff2');
    expect(geist?.crossorigin).toBe(true);
  });

  for (const name of Object.keys(PAGES) as PageName[]) {
    test(`no request of the ${name} page leaves its origin`, async ({ page, baseURL }) => {
      const urls: string[] = [];
      page.on('request', (request) => urls.push(request.url()));
      const unmocked = await open(page, name, 'light');
      if (name === 'dashboard') await waitForDashboard(page);
      await settle(page);

      // data: and blob: URLs have no network request behind them; the rest is the app's own
      const network = urls.filter((url) => /^https?:/.test(url));
      expect(network.length).toBeGreaterThan(0);
      const origin = new URL(baseURL ?? '').origin;
      expect(network.filter((url) => new URL(url).origin !== origin)).toEqual([]);
      expect(unmocked, 'api calls the fixtures do not answer').toEqual([]);
    });
  }
});
