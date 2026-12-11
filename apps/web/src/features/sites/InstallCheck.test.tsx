import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderDashboard } from '@/test/dashboard'
import { makeSite, type VerifyAnswer } from '@/test/handlers'

// The snippet as the API sends it: two lines, with markup a page would run if it were HTML
const SNIPPET = [
  '<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>',
  '<script defer data-domain="alpha.example" src="https://in.mieru.example/js/p.js"></script>',
].join('\n')
const SITE = makeSite({ id: 1, domain: 'alpha.example', snippet: SNIPPET })
const VERIFY_KEY = ['sites', 1, 'verify']

const WAITING = 'Waiting for the first event…'
const INSTALLED = 'Installed: Mieru received the first event'
const NO_EVENT =
  "No event yet. Check that the snippet is on the page, and that an ad blocker isn't blocking it."

/** The page of a site whose install check answers `installed`. */
function renderGuide(installed: VerifyAnswer = false) {
  return renderDashboard('/sites/1', { sites: [SITE], installed })
}

const normalized = (text: string) => text.replace(/\s+/g, ' ').trim()

/** Matches the one element whose whole text reads `text`, not its ancestors. */
function reading(text: string) {
  return (_content: string, element: Element | null): boolean => {
    const reads = (el: Element) => normalized(el.textContent) === text
    return element !== null && reads(element) && !Array.from(element.children).some(reads)
  }
}

/** The status line saying `text`; fails unless the text sits in a `role="status"` element. */
async function findStatus(text: string): Promise<HTMLElement> {
  const line = await screen.findByText(text)
  const status = line.closest('[role="status"]')
  if (!(status instanceof HTMLElement)) {
    throw new Error(`"${text}" is not inside a role="status" element`)
  }
  return status
}

describe('the install guide', () => {
  it('shows the snippet exactly as the API sent it, as text', async () => {
    renderGuide()

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Install the snippet' }),
    ).toBeInTheDocument()
    const block = screen.getByText(
      (_content, element) => element?.tagName === 'PRE' && element.textContent === SNIPPET,
    )
    expect(block).toBeInTheDocument()
    // Shown as HTML, the snippet would leave a script element and no text
    expect(document.querySelector('script[data-domain]')).toBeNull()
    expect(
      screen.getByText(
        reading(
          'Paste it into the <head> of every page of alpha.example, then open one in a browser.',
        ),
      ),
    ).toBeInTheDocument()
  })

  it('puts the snippet in a named region the keyboard can reach, since it scrolls at 320 px', async () => {
    const { user } = renderGuide()

    const region = await screen.findByRole('region', { name: 'Snippet' })
    expect(region.tagName).toBe('PRE')
    expect(region.textContent).toBe(SNIPPET)

    // Tab, from the page's start, reaches the snippet before the copy button
    const copy = screen.getByRole('button', { name: 'Copy snippet' })
    for (let i = 0; i < 50 && document.activeElement !== copy; i++) {
      await user.tab()
      if (document.activeElement === region) break
    }
    expect(region).toHaveFocus()
  })

  it('copies the snippet and toasts "Snippet copied"', async () => {
    const { user } = renderGuide()

    await user.click(await screen.findByRole('button', { name: 'Copy snippet' }))

    expect(await screen.findByText('Snippet copied')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe(SNIPPET)
  })

  it('toasts "Couldn\'t copy…" when the clipboard refuses, and keeps the snippet on screen', async () => {
    const { user } = renderGuide()
    const refused = new DOMException('Write permission denied', 'NotAllowedError')
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(refused)
    vi.spyOn(navigator.clipboard, 'write').mockRejectedValue(refused)

    await user.click(await screen.findByRole('button', { name: 'Copy snippet' }))

    expect(
      await screen.findByText("Couldn't copy. Select the snippet and copy it."),
    ).toBeInTheDocument()
    expect(screen.queryByText('Snippet copied')).not.toBeInTheDocument()
    expect(
      screen.getByText(
        (_content, element) => element?.tagName === 'PRE' && element.textContent === SNIPPET,
      ),
    ).toBeVisible()
  })
})

describe('the install check', () => {
  beforeEach(() => {
    // Fake time that still moves on by itself, so Testing Library's waits keep working
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.setSystemTime(new Date('2026-11-15T12:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  /** Moves time on by `ms`, 5 s at a time, so each poll's answer lands before the next. */
  async function advanceBy(ms: number): Promise<void> {
    for (let passed = 0; passed < ms; passed += 5_000) {
      await vi.advanceTimersByTimeAsync(Math.min(5_000, ms - passed))
    }
  }

  /** Waits until no check is in flight, so a count of requests stays put unless one is asked. */
  async function settled(queryClient: ReturnType<typeof renderGuide>['queryClient']) {
    await vi.waitFor(() => {
      expect(queryClient.isFetching({ queryKey: VERIFY_KEY })).toBe(0)
    })
  }

  it('says "Waiting for the first event…" in a role="status" line', async () => {
    renderGuide(false)

    const status = await findStatus(WAITING)

    expect(status).toHaveAttribute('role', 'status')
    expect(screen.queryByRole('button', { name: 'Open the dashboard' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Check again' })).not.toBeInTheDocument()
  })

  it('asks verify every 5 s while the answer is false', async () => {
    const { verifies, queryClient } = renderGuide(false)
    await findStatus(WAITING)
    // Let a refetch on mount land
    await vi.advanceTimersByTimeAsync(1_000)
    await settled(queryClient)
    const before = verifies.length

    await vi.advanceTimersByTimeAsync(3_000)
    expect(verifies).toHaveLength(before)

    await vi.advanceTimersByTimeAsync(2_000)
    await vi.waitFor(() => {
      expect(verifies).toHaveLength(before + 1)
    })

    await vi.advanceTimersByTimeAsync(5_000)
    await vi.waitFor(() => {
      expect(verifies).toHaveLength(before + 2)
    })
    expect(verifies.every((siteId) => siteId === 1)).toBe(true)
    expect(screen.getByText(WAITING)).toBeInTheDocument()
  })

  it('turns green when true arrives, offers "Open the dashboard", and asks no more', async () => {
    let installed = false
    const { verifies, queryClient } = renderGuide(() => installed)
    await findStatus(WAITING)
    installed = true

    await vi.advanceTimersByTimeAsync(5_500)

    expect(await findStatus(INSTALLED)).toBeInTheDocument()
    expect(screen.queryByText(WAITING)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open the dashboard' })).toBeInTheDocument()
    await settled(queryClient)
    const after = verifies.length

    await advanceBy(60_000)

    expect(verifies).toHaveLength(after)
  })

  it('stops asking after 10 minutes of false and offers "Check again"', async () => {
    const { verifies, queryClient } = renderGuide(false)
    await findStatus(WAITING)

    await advanceBy(590_000)
    expect(screen.getByText(WAITING)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Check again' })).not.toBeInTheDocument()

    await advanceBy(15_000)

    expect(await findStatus(NO_EVENT)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check again' })).toBeInTheDocument()
    expect(screen.queryByText(WAITING)).not.toBeInTheDocument()
    await settled(queryClient)
    const stopped = verifies.length

    await advanceBy(60_000)

    expect(verifies).toHaveLength(stopped)
  }, 20_000)

  it('asks at once on "Check again", then waits 10 more minutes', async () => {
    const { verifies, queryClient, user } = renderGuide(false)
    await findStatus(WAITING)
    await advanceBy(605_000)
    await findStatus(NO_EVENT)
    await settled(queryClient)
    const stopped = verifies.length

    await user.click(screen.getByRole('button', { name: 'Check again' }))

    // Within a second, not at the next 5 s poll
    await vi.waitFor(() => {
      expect(verifies.length).toBeGreaterThan(stopped)
    })
    expect(await findStatus(WAITING)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Check again' })).not.toBeInTheDocument()

    await advanceBy(590_000)
    expect(screen.getByText(WAITING)).toBeInTheDocument()
    // Polling again every 5 s: well over 100 asks in 590 s
    expect(verifies.length).toBeGreaterThan(stopped + 100)

    await advanceBy(15_000)
    expect(await findStatus(NO_EVENT)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check again' })).toBeInTheDocument()
  }, 30_000)
})
