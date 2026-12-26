import { randomInt, randomUUID } from 'node:crypto';

import { expect, test } from '@playwright/test';

import { resetLink } from './outbox';
import { checkPage, expectNoSidewaysScroll, logIn, logInNewUser, useTheme } from './stand';

const DESKTOP = { width: 1280, height: 720 };

for (const theme of ['light', 'dark'] as const) {
  test(`password reset: forgot password, the emailed link, a new password, a login with it (${theme} theme)`, async ({
    browser,
    page,
  }) => {
    // Another browser stays logged in to the account, to be sent to /login by the reset
    const other = await browser.newContext();
    const otherPage = await other.newPage();
    const { email } = await logInNewUser(otherPage, 'reset');
    const password = `pw-new-${randomUUID()}`;

    // A new caller per run, so reruns never reach the per-IP reset limits
    await page.setExtraHTTPHeaders({ 'X-Real-IP': `203.0.113.${String(randomInt(1, 255))}` });
    await useTheme(page, theme);
    const resetRequests: string[] = [];
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/auth/reset-password') {
        resetRequests.push(request.method());
      }
    });

    // "Forgot password?" on the login page
    await page.goto('/login');
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await checkPage(page, theme);
    await page.getByRole('link', { name: 'Forgot password?' }).click();
    await expect(page).toHaveURL((url) => url.pathname === '/forgot-password');
    await expect(
      page.getByRole('heading', { level: 1, name: 'Reset your password' }),
    ).toBeVisible();
    await checkPage(page, theme);
    await expectNoSidewaysScroll(page, 320);
    await page.setViewportSize(DESKTOP);

    // Ask for the link: the page never says whether the address has an account
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByRole('button', { name: 'Send the link' }).click();
    await expect(page.getByText(/check your inbox/i)).toBeVisible();
    await expect(
      page.getByText(`If ${email} has an account, we sent it a link. It works for 1 hour.`),
    ).toBeVisible();
    await checkPage(page, theme);

    // Opening the emailed link posts nothing until "Save the password"
    await page.goto(await resetLink(email));
    await expect(
      page.getByRole('heading', { level: 1, name: 'Choose a new password' }),
    ).toBeVisible();
    await page.waitForLoadState('networkidle');
    expect(resetRequests).toEqual([]);
    await checkPage(page, theme);
    await expectNoSidewaysScroll(page, 320);
    await page.setViewportSize(DESKTOP);
    await page.getByLabel('New password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Save the password' }).click();

    // The notice on the login page, then a login with the new password
    await expect(page).toHaveURL(
      (url) => url.pathname === '/login' && url.searchParams.get('reset') === '1',
    );
    expect(resetRequests).toEqual(['POST']);
    await expect(
      page.getByText('Your password is changed. Sign in with the new one.'),
    ).toBeVisible();
    await checkPage(page, theme);
    await logIn(page, email, password);
    await expect(page).toHaveURL((url) => url.pathname === '/sites');
    await expect(page.getByText('No sites yet')).toBeVisible();

    // The reset ended the other browser's session: its next load asks to log in
    await otherPage.goto('/sites');
    await expect(otherPage).toHaveURL((url) => url.pathname === '/login');
    await expect(otherPage.getByRole('button', { name: 'Sign in' })).toBeVisible();
    await other.close();
  });
}
