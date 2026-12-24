import { useQuery } from '@tanstack/react-query';
import { PlusIcon, XIcon } from 'lucide-react';
import { useEffect, useId, useRef } from 'react';

import { Button } from '@/shared/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuPortal,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/shared/ui/dropdown-menu';

import { filterValuesQuery } from '../api/queries';
import { displayValue, FILTER_LABELS, filterLabel } from '../lib/labels';
import {
  type DashboardSearch,
  FILTER_PARAMS,
  type FilterParam,
  type StatsParams,
} from '../model/search';

// The removed chip held focus: without a new target the keyboard falls back to the page's top
function moveFocusFrom(button: HTMLButtonElement): void {
  const chip = button.closest('li');
  const neighbour = chip?.nextElementSibling ?? chip?.previousElementSibling;
  const target = neighbour?.querySelector('button') ?? document.querySelector('h1');
  target?.focus();
}

type OnAdd = (property: FilterParam, value: string) => void;

export function FilterBar({
  siteId,
  params,
  search,
  onAdd,
  onRemove,
}: {
  siteId: number;
  params: StatsParams;
  search: DashboardSearch;
  onAdd: OnAdd;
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
  const unfiltered = FILTER_PARAMS.filter((property) => search[property] === undefined);
  const lastLeft = unfiltered.length === 1 ? unfiltered[0] : undefined;
  const chips = useRef<HTMLUListElement>(null);
  const picking = useRef<FilterParam | undefined>(undefined);
  // Picking the last property removes "Add filter", which held the focus: the new chip's ×
  // takes it, as the page's top would otherwise. A page opened fully filtered keeps its focus
  useEffect(() => {
    const picked = picking.current;
    picking.current = lastLeft;
    if (picked === undefined || unfiltered.length > 0) return;
    if (document.activeElement !== null && document.activeElement !== document.body) return;
    const chip = chips.current?.children[FILTER_PARAMS.indexOf(picked)];
    chip?.querySelector('button')?.focus();
  }, [lastLeft, unfiltered.length]);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span id={labelId} className="mr-1 label-caps">
        Filters
      </span>
      {active.length > 0 && (
        <ul
          ref={chips}
          className="flex max-w-full flex-wrap items-center gap-2"
          aria-labelledby={labelId}
        >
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
      )}
      {unfiltered.length > 0 && (
        <AddFilter siteId={siteId} params={params} properties={unfiltered} onAdd={onAdd} />
      )}
    </div>
  );
}

// The open menu lives in Radix's state, never in the URL, until a value is picked
function AddFilter({
  siteId,
  params,
  properties,
  onAdd,
}: {
  siteId: number;
  params: StatsParams;
  properties: FilterParam[];
  onAdd: OnAdd;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="gap-1 text-[13px] text-muted-foreground">
          <PlusIcon className="size-3.5" aria-hidden />
          Add filter
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-auto min-w-44">
        {properties.map((property) => (
          <DropdownMenuSub key={property}>
            <DropdownMenuSubTrigger>{FILTER_LABELS[property]}</DropdownMenuSubTrigger>
            {/* Portalled, since the menu's own animation would trap a fixed submenu inside it */}
            <DropdownMenuPortal>
              {/* As wide as the room beside the menu, since a phone has none on either side */}
              <DropdownMenuSubContent className="max-h-(--radix-dropdown-menu-content-available-height) max-w-[min(20rem,var(--radix-dropdown-menu-content-available-width))] min-w-[min(96px,var(--radix-dropdown-menu-content-available-width))] overflow-y-auto">
                <FilterValues siteId={siteId} params={params} property={property} onAdd={onAdd} />
              </DropdownMenuSubContent>
            </DropdownMenuPortal>
          </DropdownMenuSub>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// Mounted only while its submenu is open, so a property's values load when it is opened
function FilterValues({
  siteId,
  params,
  property,
  onAdd,
}: {
  siteId: number;
  params: StatsParams;
  property: FilterParam;
  onAdd: OnAdd;
}) {
  const values = useQuery(filterValuesQuery(siteId, params, property));
  if (values.data === undefined)
    return (
      <DropdownMenuItem disabled>
        {values.isError ? "Couldn't load values" : 'Loading…'}
      </DropdownMenuItem>
    );
  if (values.data.length === 0) return <DropdownMenuItem disabled>No values</DropdownMenuItem>;
  return values.data.map(({ value }) => {
    const shown = displayValue(property, value);
    return (
      // A value holding `;` can't be picked: the API's `filters` has no escape for it
      <DropdownMenuItem
        key={value}
        disabled={value.includes(';')}
        onSelect={() => {
          onAdd(property, value);
        }}
      >
        {/* Visitor text is rendered as text, never as HTML */}
        <span className="truncate" title={shown}>
          {shown}
        </span>
      </DropdownMenuItem>
    );
  });
}
