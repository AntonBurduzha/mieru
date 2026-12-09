import { randomInt, randomUUID } from 'node:crypto'

import { expect, test } from '@playwright/test'

import { verifyLink } from './outbox'

// Focus after a navigation lands on the new page's <h1> (frontend.md section 4). Checked in a
// real browser: jsdom closes a Radix menu in another order and can't show the menu case
test('focus: choosing Settings in the account menu puts focus on its <h1>', async ({ page }) => {
  const email = `focus-${randomUUID()}@example.com`
  const password = `pw-${randomUUID()}`
  const headers = { 'X-Real-IP': `203.0.113.${String(randomInt(1, 255))}` }
  await page.setExtraHTTPHeaders(headers)

  // A verified user, made through the API: this test is about the menu, not the sign-up
  const register = await page.request.post('/api/v1/auth/register', {
    data: { email, password },
    headers,
  })
  expect(register.status()).toBe(202)
  const token = new URL(await verifyLink(email), 'http://localhost').searchParams.get('token')
  const verify = await page.request.post('/api/v1/auth/verify-email', {
    data: { token },
    headers,
  })
  expect(verify.status()).toBe(200)

  await page.goto('/login')
  await page.getByLabel('Email', { exact: true }).fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByText('No sites yet')).toBeVisible()

  // The keyboard path of criterion 10: open the menu, choose Settings
  await page.getByRole('button', { name: 'Account' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('menuitem', { name: 'Settings' })).toBeFocused()
  await page.keyboard.press('Enter')

  const heading = page.getByRole('heading', { level: 1, name: 'Settings' })
  await expect(heading).toBeFocused()
  // The menu gives focus back to its button as it closes; the heading must keep it
  await page.waitForTimeout(300)
  await expect(heading).toBeFocused()

  // Settings again, from /settings: no new page, so focus goes back to the menu's button
  const account = page.getByRole('button', { name: 'Account' })
  await account.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('menuitem', { name: 'Settings' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(account).toBeFocused()
})
