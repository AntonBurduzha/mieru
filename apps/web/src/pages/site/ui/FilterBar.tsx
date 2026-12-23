import { XIcon } from 'lucide-react';
import { useId } from 'react';

import { displayValue, FILTER_LABELS, filterLabel } from '../lib/labels';
import { type DashboardSearch, FILTER_PARAMS, type FilterParam } from '../model/search';

// The removed chip held focus: without a new target the keyboard falls back to the page's top
function moveFocusFrom(button: HTMLButtonElement): void {
  const chip = button.closest('li');
  const neighbour = chip?.nextElementSibling ?? chip?.previousElementSibling;
  const target = neighbour?.querySelector('button') ?? document.querySelector('h1');
  target?.focus();
}

export function FilterBar({
  search,
  onRemove,
}: {
  search: DashboardSearch;
  onRemove: (property: FilterParam) => void;
}) {
  const labelId = useId();
  const active = FILTER_PARAMS.flatMap((property) => {
    const value = search[property];
    return value === undefined
      ? []
      : [
          {
            property,
            lead: `${FILTER_LABELS[property]} is`,
            shown: displayValue(property, value),
            label: filterLabel(property, value),
          },
        ];
  });
  if (active.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span id={labelId} className="mr-1 label-caps">
        Filters
      </span>
      <ul className="flex max-w-full flex-wrap items-center gap-2" aria-labelledby={labelId}>
        {active.map(({ property, lead, shown, label }) => (
          <li
            key={property}
            className="flex h-7 max-w-full items-center rounded-md border bg-card pl-2.5 text-[13px]"
          >
            {/* Visitor text is rendered as text, never as HTML */}
            <span className="min-w-0 truncate" title={label}>
              <span className="text-muted-foreground">{lead}</span>{' '}
              <span className="font-medium text-foreground">{shown}</span>
            </span>
            <button
              type="button"
              aria-label={`Remove filter: ${label}`}
              onClick={(event) => {
                moveFocusFrom(event.currentTarget);
                onRemove(property);
              }}
              className="inline-flex h-6.5 w-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
            >
              <XIcon className="size-3.5" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
