import { XIcon } from 'lucide-react'

import { countryName } from '@/lib/format'

import { FILTER_LABELS } from './labels'
import { type DashboardSearch, FILTER_PARAMS, type FilterParam } from './search'

/** "Source is Google", "Country is Germany". */
export function filterLabel(property: FilterParam, value: string): string {
  const shown = property === 'country' ? countryName(value) : value
  return `${FILTER_LABELS[property]} is ${shown}`
}

/**
 * The chip about to go has the focus: hand it to the next chip, else the one before, else the
 * page's heading, so a keyboard user doesn't fall back to the top of the page.
 */
function moveFocusFrom(button: HTMLButtonElement): void {
  const chip = button.closest('li')
  const neighbour = chip?.nextElementSibling ?? chip?.previousElementSibling
  const target = neighbour?.querySelector('button') ?? document.querySelector('h1')
  target?.focus()
}

/** One chip per active filter; a chip's × removes its URL param. Nothing without filters. */
export function FilterBar({
  search,
  onRemove,
}: {
  search: DashboardSearch
  onRemove: (property: FilterParam) => void
}) {
  const active = FILTER_PARAMS.flatMap((property) => {
    const value = search[property]
    return value === undefined ? [] : [{ property, label: filterLabel(property, value) }]
  })
  if (active.length === 0) return null
  return (
    <ul className="flex flex-wrap items-center gap-2" aria-label="Filters">
      {active.map(({ property, label }) => (
        <li
          key={property}
          className="flex max-w-full items-center gap-1 rounded-full border bg-muted/50 py-0.5 pr-0.5 pl-3 text-sm"
        >
          {/* Visitor text, rendered as text (frontend.md section 8) */}
          <span className="min-w-0 truncate" title={label}>
            {label}
          </span>
          <button
            type="button"
            aria-label={`Remove filter: ${label}`}
            onClick={(event) => {
              moveFocusFrom(event.currentTarget)
              onRemove(property)
            }}
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <XIcon className="size-3.5" aria-hidden />
          </button>
        </li>
      ))}
    </ul>
  )
}
