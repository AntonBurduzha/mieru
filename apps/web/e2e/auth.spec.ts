import { randomInt, randomUUID } from 'node:crypto';

import { expect, test } from '@playwright/test';

import { verifyLink } from './outbox';
import { checkPage, logIn, useTheme } from './stand';

for (const theme of ['light', 'dark'] as const) {
  test(`auth: sign up, verify by the emailed link, log in and out (${theme} theme)`, async ({
    page,
  }) => {
    const email = `auth-${randomUUID()}@example.com`;
    const password = `pw-${randomUUID()}`;
    // A new caller per run, so reruns never reach the per-IP sign-up limit
    await page.setExtraHTTPHeaders({ 'X-Real-IP': `203.0.113.${String(randomInt(1, 255))}` });
    await useTheme(page, theme);
    const verifyRequests: string[] = [];
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/auth/verify-email') {
        verifyRequests.push(request.method());
      }
    });

    // Sign up
    await page.goto('/register');
    await expect(page.getByRole('button', { name: 'Sign up' })).toBeVisible();
    await checkPage(page, theme);
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign up' }).click();
    await expect(page.getByText(/check your inbox/i)).toBeVisible();
    await checkPage(page, theme);

    // Opening the emailed link verifies nothing until "Confirm" is clicked
    await page.goto(await verifyLink(email));
    const confirm = page.getByRole('button', { name: 'Confirm' });
    await expect(confirm).toBeVisible();
    await page.waitForLoadState('networkidle');
    expect(verifyRequests).toEqual([]);
    await checkPage(page, theme);
    await confirm.click();
    await expect(page).toHaveURL(
      (url) => url.pathname === '/login' && url.searchParams.get('verified') === '1',
    );
    expect(verifyRequests).toEqual(['POST']);
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await checkPage(page, theme);

    // Log in: no sites yet, and no banner, since the email is verified
    await logIn(page, email, password);
    await expect(page).toHaveURL((url) => url.pathname === '/sites');
    await expect(page.getByText('No sites yet')).toBeVisible();
    await expect(page.getByText(/verify your email/i)).toHaveCount(0);
    await checkPage(page, theme);

    // Log out from the account menu
    await page.getByRole('button', { name: /account/i }).click();
    await page.getByRole('menuitem', { name: 'Log out' }).click();
    await expect(page).toHaveURL((url) => url.pathname === '/login');
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await checkPage(page, theme);

    // The session is gone: /sites asks to log in, and logging in comes back to it
    await page.goto('/sites');
    await expect(page).toHaveURL(
      (url) => url.pathname === '/login' && url.searchParams.get('redirect') === '/sites',
    );
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await checkPage(page, theme);
    await logIn(page, email, password);
    await expect(page).toHaveURL((url) => url.pathname === '/sites');
    await expect(page.getByText('No sites yet')).toBeVisible();
  });
}
