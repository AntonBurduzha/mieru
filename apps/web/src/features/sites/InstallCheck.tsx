import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'

import { type Site, VERIFY_TIMEOUT_MS, verifyQuery } from './queries'

const WAITING = 'Waiting for the first event…'
const INSTALLED = 'Installed: Mieru received the first event'
const NO_EVENT =
  "No event yet. Check that the snippet is on the page, and that an ad blocker isn't blocking it."

/**
 * The page of a site without events: its snippet, a copy button, and a live check that asks
 * every 5 s whether the first event has arrived. After 10 minutes without one it stops asking
 * and offers "Check again", which asks at once and waits 10 more minutes. Once green,
 * "Open the dashboard" calls `onDone`.
 */
export function InstallCheck({ site, onDone }: { site: Site; onDone: () => void }) {
  // Each wait gets its own number: "Check again" starts a new one, and with it a new timer
  const [wait, setWait] = useState(0)
  const [timedOut, setTimedOut] = useState(false)
  // Disabled once timed out: no poll and no refetch on focus. Enabled again, a stale query
  // asks at once
  const check = useQuery({ ...verifyQuery(site.id), enabled: !timedOut })
  const installed = check.data === true
  const headingId = useId()

  useEffect(() => {
    if (installed) return
    const timer = setTimeout(() => {
      setTimedOut(true)
    }, VERIFY_TIMEOUT_MS)
    return () => {
      clearTimeout(timer)
    }
  }, [wait, installed])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(site.snippet)
    } catch {
      toast.error("Couldn't copy. Select the snippet and copy it.")
      return
    }
    toast.success('Snippet copied')
  }

  const status = installed ? INSTALLED : timedOut ? NO_EVENT : WAITING

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold break-all">{site.domain}</h1>
      <section aria-labelledby={headingId} className="flex flex-col gap-4">
        <h2 id={headingId} className="text-lg font-semibold">
          Install the snippet
        </h2>
        <p className="text-sm text-muted-foreground">
          Paste it into the <code className="font-mono">{'<head>'}</code> of every page of{' '}
          <span className="break-all">{site.domain}</span>, then open one in a browser.
        </p>
        {/* Text, never HTML: React escapes it, so the markup shows and nothing runs. At
            320 px the lines overflow and the box scrolls sideways: a named region in the
            tab order, so the keyboard can reach it and scroll it with the arrow keys */}
        <pre
          role="region"
          aria-label="Snippet"
          // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="overflow-x-auto rounded-md border bg-muted p-3 font-mono text-xs whitespace-pre outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {site.snippet}
        </pre>
        <div>
          <Button type="button" variant="outline" onClick={() => void copy()}>
            Copy snippet
          </Button>
        </div>
      </section>
      <div className="flex flex-col items-start gap-3">
        <p role="status" className="text-sm">
          {status}
        </p>
        {installed && (
          <Button type="button" onClick={onDone}>
            Open the dashboard
          </Button>
        )}
        {!installed && timedOut && (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setTimedOut(false)
              setWait((n) => n + 1)
            }}
          >
            Check again
          </Button>
        )}
      </div>
    </div>
  )
}
