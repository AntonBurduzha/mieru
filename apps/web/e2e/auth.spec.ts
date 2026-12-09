import { randomInt, randomUUID } from 'node:crypto'

import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, test } from '@playwright/test'

import { verifyLink } from './outbox'

// The quality bar is WCAG 2.2 AA (frontend.md section 2)
const WCAG_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

async function expectNoAxeViolations(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG_AA).analyze()
  expect(violations).toEqual([])
}

async function logIn(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel('Email', { exact: true }).fill(email)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Log in' }).click()
}

for (const theme of ['light', 'dark'] as const) {
  test(`auth: sign up, verify by the emailed link, log in and out (${theme} theme)`, async ({
    page,
  }) => {
    const email = `auth-${randomUUID()}@example.com`
    const password = `pw-${randomUUID()}`
    // A new caller per run, so reruns never reach the per-IP sign-up limit
    await page.setExtraHTTPHeaders({ 'X-Real-IP': `203.0.113.${String(randomInt(1, 255))}` })
    // Saved before any page script runs, so theme-init.js applies it on every load
    await page.addInitScript((saved) => {
      localStorage.setItem('mieru-theme', saved)
    }, theme)
    const verifyRequests: string[] = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/auth/verify-email') {
        verifyRequests.push(request.method())
      }
    })

    /** The page is in this run's theme, and axe finds nothing on it. */
    async function checkPage(): Promise<void> {
      const html = page.locator('html')
      if (theme === 'dark') await expect(html).toHaveClass(/\bdark\b/)
      else await expect(html).not.toHaveClass(/\bdark\b/)
      await expectNoAxeViolations(page)
    }

    // Sign up
    await page.goto('/register')
    await expect(page.getByRole('button', { name: 'Sign up' })).toBeVisible()
    await checkPage()
    await page.getByLabel('Email', { exact: true }).fill(email)
    await page.getByLabel('Password', { exact: true }).fill(password)
    await page.getByRole('button', { name: 'Sign up' }).click()
    await expect(page.getByText(/check your inbox/i)).toBeVisible()
    await checkPage()

    // Opening the emailed link verifies nothing until "Confirm" is clicked
    await page.goto(await verifyLink(email))
    const confirm = page.getByRole('button', { name: 'Confirm' })
    await expect(confirm).toBeVisible()
    await page.waitForLoadState('networkidle')
    expect(verifyRequests).toEqual([])
    await checkPage()
    await confirm.click()
    await expect(page).toHaveURL(
      (url) => url.pathname === '/login' && url.searchParams.get('verified') === '1',
    )
    expect(verifyRequests).toEqual(['POST'])
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await checkPage()

    // Log in: no sites yet, and no banner, since the email is verified
    await logIn(page, email, password)
    await expect(page).toHaveURL((url) => url.pathname === '/sites')
    await expect(page.getByText('No sites yet')).toBeVisible()
    await expect(page.getByText(/verify your email/i)).toHaveCount(0)
    await checkPage()

    // Log out from the account menu
    await page.getByRole('button', { name: /account/i }).click()
    await page.getByRole('menuitem', { name: 'Log out' }).click()
    await expect(page).toHaveURL((url) => url.pathname === '/login')
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await checkPage()

    // The session is gone: /sites asks to log in, and logging in comes back to it
    await page.goto('/sites')
    await expect(page).toHaveURL(
      (url) => url.pathname === '/login' && url.searchParams.get('redirect') === '/sites',
    )
    await expect(page.getByRole('button', { name: 'Log in' })).toBeVisible()
    await checkPage()
    await logIn(page, email, password)
    await expect(page).toHaveURL((url) => url.pathname === '/sites')
    await expect(page.getByText('No sites yet')).toBeVisible()
  })
}
