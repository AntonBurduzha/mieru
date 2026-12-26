import {
  AppWindowIcon,
  GlobeIcon,
  type LucideIcon,
  MonitorIcon,
  SmartphoneIcon,
  SquareArrowUpRightIcon,
  TabletIcon,
} from 'lucide-react';

import { cn } from '@/shared/lib/cn';

import {
  browserIcon,
  flagUrl,
  type IconKey,
  type Logo,
  type Mark,
  osIcon,
  sourceIcon,
} from '../lib/icons';
import type { FilterParam } from '../model/search';
import { DARK_LOGOS, logoUrl, MARKS } from './icons/marks';

const GLYPHS = {
  globe: GlobeIcon,
  link: SquareArrowUpRightIcon,
  browser: AppWindowIcon,
  os: MonitorIcon,
} as const;

const ICONS: Partial<Record<FilterParam, (value: string) => IconKey>> = {
  source: sourceIcon,
  browser: browserIcon,
  os: osIcon,
};

const DEVICES: Partial<Record<string, LucideIcon>> = { mobile: SmartphoneIcon, tablet: TabletIcon };

const GLYPH_CLASS = 'size-4 shrink-0 text-muted-foreground';

export function BreakdownIcon({ property, value }: { property: FilterParam; value: string }) {
  if (property === 'country') return <Flag code={value} />;
  if (property === 'device') {
    const lower = value.toLowerCase();
    const Device = (Object.hasOwn(DEVICES, lower) ? DEVICES[lower] : undefined) ?? MonitorIcon;
    return <Device className={GLYPH_CLASS} strokeWidth={1.5} aria-hidden />;
  }
  const iconOf = ICONS[property];
  if (iconOf === undefined) return null;
  const key = iconOf(value);
  if (isGlyph(key)) {
    const Glyph = GLYPHS[key];
    return <Glyph className={GLYPH_CLASS} strokeWidth={1.5} aria-hidden />;
  }
  return <Brand brand={key} />;
}

function isGlyph(key: IconKey): key is keyof typeof GLYPHS {
  return Object.hasOwn(GLYPHS, key);
}

function isMark(brand: Logo | Mark): brand is Mark {
  return Object.hasOwn(MARKS, brand);
}

// A logo is its own file, fetched when its row shows; the three simple-icons marks are inline,
// in their brand's `hex`. A black one turns white on the dark theme
function Brand({ brand }: { brand: Logo | Mark }) {
  const box = cn('size-4 shrink-0', DARK_LOGOS.has(brand) && 'dark:invert');
  if (isMark(brand)) {
    const { path, hex } = MARKS[brand];
    return (
      <svg viewBox="0 0 24 24" aria-hidden className={box}>
        <path d={path} fill={`#${hex}`} />
      </svg>
    );
  }
  return <img src={logoUrl(brand)} alt="" aria-hidden width={16} height={16} className={box} />;
}

// Each flag is its own file, fetched when its row shows; ZZ, or a code with no flag, gets a
// blank one
function Flag({ code }: { code: string }) {
  const url = flagUrl(code);
  const box = 'h-3 w-4 shrink-0 rounded-xs';
  if (url === null) {
    return (
      <svg viewBox="0 0 16 12" aria-hidden className={box}>
        <rect width="16" height="12" rx="2" className="fill-border" />
      </svg>
    );
  }
  return (
    <img
      src={url}
      alt=""
      aria-hidden
      width={16}
      height={12}
      className={cn(box, 'outline-1 -outline-offset-1 outline-foreground/10')}
    />
  );
}
