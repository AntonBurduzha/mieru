import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { meHandler } from '@/test/handlers'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'

/** Resolves after the browser's next frame, when a pending focus move would have run. */
function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    requestAnimationFrame(() => {
      resolve()
    })
  })
}

describe('focus after a navigation', () => {
  it('stays where it is on the first load, so typing into a field is never cut off', async () => {
    server.use(meHandler(null))
    renderApp('/login?redirect=%2Fsites')

    await screen.findByLabelText('Email')
    await nextFrame()
    await nextFrame()

    // A move here would land in the middle of whatever the user is typing
    expect(document.body).toHaveFocus()
  })

  it('a focus move still pending when the app unmounts never reaches the next page', async () => {
    server.use(meHandler(null))
    const first = renderApp('/login')
    await screen.findByLabelText('Email')
    // The navigation resolves and schedules its focus move; the app goes before it runs
    await first.router.navigate({ to: '/register' })
    first.unmount()

    renderApp('/login')
    await screen.findByLabelText('Email')
    await nextFrame()
    await nextFrame()

    expect(document.body).toHaveFocus()
  })

  it("moves to the new page's <h1>, so a screen reader announces it", async () => {
    server.use(meHandler(null))
    const { user } = renderApp('/login')

    await user.click(await screen.findByRole('link', { name: 'Sign up' }))

    const heading = await screen.findByRole('heading', { level: 1, name: 'Sign up' })
    await waitFor(() => {
      expect(heading).toHaveFocus()
    })
  })
})
