import type { FilterParam } from './search'

/** One tab of a panel: the property it breaks down by, its label, and its noun in a sentence. */
export interface PanelTab {
  property: FilterParam
  label: string
  /** "No <noun> in the last 30 days" */
  noun: string
}

/** A breakdown panel: a section named `name`, with tabs when it has more than one. */
export interface Panel {
  name: string
  tabs: readonly [PanelTab, ...PanelTab[]]
}

function tab(property: FilterParam, label: string, noun = label.toLowerCase()): PanelTab {
  return { property, label, noun }
}

/** The four panels under the chart, in the order they show (frontend.md section 8). */
export const PANELS: readonly Panel[] = [
  {
    name: 'Sources',
    tabs: [
      tab('source', 'Sources'),
      // "UTM" keeps its capitals in a sentence
      tab('utm_source', 'UTM sources', 'UTM sources'),
      tab('utm_medium', 'UTM mediums', 'UTM mediums'),
      tab('utm_campaign', 'UTM campaigns', 'UTM campaigns'),
    ],
  },
  {
    name: 'Pages',
    tabs: [tab('page', 'Pages'), tab('entry_page', 'Entry pages'), tab('exit_page', 'Exit pages')],
  },
  { name: 'Countries', tabs: [tab('country', 'Countries')] },
  {
    name: 'Devices',
    tabs: [
      tab('device', 'Devices'),
      tab('browser', 'Browsers'),
      tab('os', 'OS', 'operating systems'),
    ],
  },
]
