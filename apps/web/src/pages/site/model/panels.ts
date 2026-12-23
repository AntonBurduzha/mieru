import type { FilterParam } from './search';

export interface PanelTab {
  property: FilterParam;
  label: string;
  noun: string;
}

export interface Panel {
  name: string;
  tabs: readonly [PanelTab, ...PanelTab[]];
}

function tab(property: FilterParam, label: string, noun = label.toLowerCase()): PanelTab {
  return { property, label, noun };
}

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
];
