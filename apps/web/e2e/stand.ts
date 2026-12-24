import { execFile } from 'node:child_process';
import { randomInt, randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

import AxeBuilder from '@axe-core/playwright';
import { expect, type Locator, type Page } from '@playwright/test';

import { verifyLink } from './outbox';

const run = promisify(execFile);
const BACKEND = fileURLToPath(new URL('../../backend/', import.meta.url));

// The api's CSRF check (api/origin.py) wants the app's own origin on a write
const ORIGIN = 'http://localhost:3000';

// The quality bar is WCAG 2.2 AA (frontend.md "Quality bar")
const WCAG_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

// "Visits" must not match "Visit duration" or "Unique visitors"
export const CARDS = {
  visitors: /Unique visitors/,
  visits: /\bVisits\b/,
  pageviews: /Pageviews/,
  bounce_rate: /Bounce rate/,
  visit_duration: /Visit duration/,
} as const;

export type Theme = 'light' | 'dark';

export interface Stand {
  siteId: number;
  domain: string;
}

export async function expectNoAxeViolations(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG_AA).analyze();
  expect(violations).toEqual([]);
}

/** Saved before any page script runs, so theme-init.js applies it on every load. */
export async function useTheme(page: Page, theme: Theme): Promise<void> {
  await page.addInitScript((saved) => {
    localStorage.setItem('mieru-theme', saved);
  }, theme);
}

/** The page is in `theme`, and axe finds nothing on it. */
export async function checkPage(page: Page, theme: Theme): Promise<void> {
  const html = page.locator('html');
  if (theme === 'dark') await expect(html).toHaveClass(/\bdark\b/);
  else await expect(html).not.toHaveClass(/\bdark\b/);
  await expectNoAxeViolations(page);
}

/** At `width` px the page doesn't scroll sideways. */
export async function expectNoSidewaysScroll(page: Page, width: number): Promise<void> {
  await page.setViewportSize({ width, height: 800 });
  await expect
    .poll(() =>
      page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    )
    .toBe(0);
}

/** The element's right edge is inside a page `width` px wide. */
export async function expectInside(element: Locator, width: number): Promise<void> {
  const box = await element.boundingBox();
  expect(box).not.toBeNull();
  expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(width);
}

/** Logs in through the login form on the current page. */
export async function logIn(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
}

/** A new user: their email, and the headers each of their API calls carries. */
export interface User {
  email: string;
  headers: Record<string, string>;
}

/**
 * A new verified user, registered and verified through the API, then logged in through the
 * page, which shows "No sites yet".
 */
export async function logInNewUser(page: Page, prefix: string): Promise<User> {
  const email = `${prefix}-${randomUUID()}@example.com`;
  const password = `pw-${randomUUID()}`;
  // A new caller per run, so reruns never reach the per-IP sign-up and login limits
  const headers = { 'X-Real-IP': `203.0.113.${String(randomInt(1, 255))}` };
  await page.setExtraHTTPHeaders(headers);

  const register = await page.request.post('/api/v1/auth/register', {
    data: { email, password },
    headers,
  });
  expect(register.status()).toBe(202);
  const token = new URL(await verifyLink(email), 'http://localhost').searchParams.get('token');
  const verify = await page.request.post('/api/v1/auth/verify-email', {
    data: { token },
    headers,
  });
  expect(verify.status()).toBe(200);

  await page.goto('/login');
  await logIn(page, email, password);
  await expect(page.getByText('No sites yet')).toBeVisible();
  return { email, headers };
}

/** Fake traffic for a site through `mieru.tools.seed`: `events` events over the last `days`. */
export async function seed(siteId: number, events: number, days: number): Promise<void> {
  const { stdout } = await run(
    'uv',
    [
      'run',
      '--directory',
      BACKEND,
      'python',
      '-m',
      'mieru.tools.seed',
      '--site-id',
      String(siteId),
      '--events',
      String(events),
      '--days',
      String(days),
    ],
    { timeout: 60_000 },
  );
  expect(stdout).toContain(`inserted ${String(events)} events for site ${String(siteId)}`);
}

/**
 * A verified user, logged in on `page`, with one new site seeded with fake traffic through
 * `mieru.tools.seed`: 400 events over 20 days, so every number stays under 1,000.
 */
export async function standUp(page: Page, prefix: string): Promise<Stand> {
  const { headers } = await logInNewUser(page, prefix);

  const domain = `${prefix}-${randomUUID().slice(0, 8)}.example`;
  const created = await page.request.post('/api/v1/sites', {
    data: { domain },
    headers: { ...headers, Origin: ORIGIN },
  });
  expect(created.status()).toBe(201);
  const site = (await created.json()) as { id: number; domain: string };

  await seed(site.id, 400, 20);
  return { siteId: site.id, domain: site.domain };
}

/** One more site for the logged-in user, as `POST /api/v1/sites` makes it: no seed, no events. */
export async function addSite(page: Page, prefix: string): Promise<Stand> {
  const domain = `${prefix}-${randomUUID().slice(0, 8)}.example`;
  const created = await page.request.post('/api/v1/sites', {
    data: { domain },
    headers: { Origin: ORIGIN },
  });
  expect(created.status()).toBe(201);
  const site = (await created.json()) as { id: number; domain: string };
  return { siteId: site.id, domain: site.domain };
}

export interface Aggregate {
  results: Record<string, { value: number }>;
}

export interface Timeseries {
  results: ({ date: string } & Record<string, number | string | null | undefined>)[];
}

export interface Realtime {
  visitors: number;
}

/** One page of a breakdown: each row holds its property's value and the metrics asked. */
export interface Breakdown {
  results: Record<string, string | number | null | undefined>[];
  next_page?: number | null;
}

/** What the API answers for a site's stats: the numbers the page must show. */
export async function stats<T extends Aggregate | Timeseries | Realtime | Breakdown>(
  page: Page,
  siteId: number,
  kind: 'aggregate' | 'timeseries' | 'realtime' | 'breakdown',
  query: Record<string, string> = {},
): Promise<T> {
  const response = await page.request.get(
    `/api/v1/sites/${String(siteId)}/stats/${kind}?${new URLSearchParams(query).toString()}`,
  );
  expect(response.status()).toBe(200);
  return (await response.json()) as T;
}

/** The value of one metric in an aggregate. */
export function valueOf(aggregate: Aggregate, metric: string): number {
  const result = aggregate.results[metric];
  if (!result) throw new Error(`the aggregate has no ${metric}`);
  return result.value;
}

/**
 * A duration as the cards show it, from the spec's examples ("0s", "2m 31s", "1h 2m"). A zero
 * last part may be shown or left out ("2m" or "2m 0s").
 */
export function durationPattern(seconds: number): RegExp {
  if (seconds < 60) return new RegExp(`^${String(seconds)}s$`);
  if (seconds < 3600) {
    const [m, s] = [Math.floor(seconds / 60), seconds % 60];
    return new RegExp(s === 0 ? `^${String(m)}m( 0s)?$` : `^${String(m)}m ${String(s)}s$`);
  }
  const [h, m] = [Math.floor(seconds / 3600), Math.floor((seconds % 3600) / 60)];
  return new RegExp(m === 0 ? `^${String(h)}h( 0m)?$` : `^${String(h)}h ${String(m)}m$`);
}
