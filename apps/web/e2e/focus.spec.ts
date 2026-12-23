import { expect, test } from '@playwright/test';

import { logInNewUser } from './stand';

// Focus after a navigation lands on the new page's <h1> (frontend.md section 4). Checked in a
// real browser: jsdom closes a Radix menu in another order and can't show the menu case
test('focus: choosing Settings in the account menu puts focus on its <h1>', async ({ page }) => {
  // A verified user, made through the API: this test is about the menu, not the sign-up
  await logInNewUser(page, 'focus');

  // The keyboard path of criterion 10: open the menu, choose Settings
  await page.getByRole('button', { name: 'Account' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('menuitem', { name: 'Settings' })).toBeFocused();
  await page.keyboard.press('Enter');

  const heading = page.getByRole('heading', { level: 1, name: 'Settings' });
  await expect(heading).toBeFocused();
  // The menu gives focus back to its button as it closes; the heading must keep it
  await page.waitForTimeout(300);
  await expect(heading).toBeFocused();

  // Settings again, from /settings: no new page, so focus goes back to the menu's button
  const account = page.getByRole('button', { name: 'Account' });
  await account.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('menuitem', { name: 'Settings' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(account).toBeFocused();
});
