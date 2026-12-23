import { siBaidu, siEcosia, siWikipedia, type SimpleIcon } from 'simple-icons';

import type { Logo, Mark } from '../../lib/icons';

// The three brands svg-logos lacks, drawn inline in their simple-icons colour
export const MARKS: Record<Mark, SimpleIcon> = {
  baidu: siBaidu,
  ecosia: siEcosia,
  wikipedia: siWikipedia,
};

// Every logo is its own asset file, never inlined, fetched only when a row shows it
const LOGOS = import.meta.glob<string>('./*.svg', {
  query: '?url&no-inline',
  import: 'default',
  eager: true,
});

export function logoUrl(logo: Logo): string | undefined {
  return LOGOS[`./${logo}.svg`];
}

// Black logos, turned white on the dark theme so they read on its ground
export const DARK_LOGOS: ReadonlySet<Logo | Mark> = new Set([
  'apple',
  'github-icon',
  'instagram-icon',
  'openai-icon',
  'tiktok-icon',
  'x',
  'wikipedia',
]);
