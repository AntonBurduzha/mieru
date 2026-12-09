import { useRouter } from '@tanstack/react-router'
import { useEffect } from 'react'

/**
 * After a navigation to another page, focus moves to its <h1>, so a screen reader announces
 * the new page (frontend.md section 4). Not on the first load: the browser starts at the top.
 */
export function useFocusHeadingOnNavigation(): void {
  const router = useRouter()
  useEffect(() => {
    let frame: number | undefined
    const unsubscribe = router.subscribe('onResolved', ({ fromLocation, toLocation }) => {
      if (fromLocation === undefined || fromLocation.pathname === toLocation.pathname) return
      // The new page renders after the router resolves; look for its heading once it has.
      // A newer navigation, or the app going away, cancels a move not yet made
      if (frame !== undefined) cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        frame = undefined
        const heading = document.querySelector('h1')
        if (heading === null) return
        if (!heading.hasAttribute('tabindex')) heading.setAttribute('tabindex', '-1')
        heading.focus()
      })
    })
    return () => {
      unsubscribe()
      if (frame !== undefined) cancelAnimationFrame(frame)
    }
  }, [router])
}
