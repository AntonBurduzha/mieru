import { flagCode } from '@/shared/lib/format';

// A brand's coloured logo, named as in svg-logos (`ui/icons/<name>.svg`), or for the three
// brands svg-logos lacks, a simple-icons slug (`ui/icons/marks.ts`)
export type Logo =
  | 'android-icon'
  | 'apple'
  | 'bing'
  | 'brave'
  | 'chrome'
  | 'duckduckgo'
  | 'facebook'
  | 'firefox'
  | 'github-icon'
  | 'gitlab-icon'
  | 'google-icon'
  | 'instagram-icon'
  | 'linkedin-icon'
  | 'linux-tux'
  | 'microsoft-edge'
  | 'microsoft-windows-icon'
  | 'openai-icon'
  | 'opera'
  | 'perplexity-icon'
  | 'pinterest'
  | 'reddit-icon'
  | 'safari'
  | 'telegram'
  | 'tiktok-icon'
  | 'vivaldi-icon'
  | 'x'
  | 'ycombinator'
  | 'youtube-icon';

export type Mark = 'baidu' | 'ecosia' | 'wikipedia';

type Brand = Logo | Mark;

export type IconKey = Brand | 'globe' | 'link' | 'browser' | 'os';

// The writer's source names (writer/sources.py); Yahoo and Yandex, with no square logo, get
// the globe
const SOURCES: Record<string, Brand> = {
  Google: 'google-icon',
  Bing: 'bing',
  DuckDuckGo: 'duckduckgo',
  Baidu: 'baidu',
  Ecosia: 'ecosia',
  'Brave Search': 'brave',
  Facebook: 'facebook',
  Instagram: 'instagram-icon',
  X: 'x',
  LinkedIn: 'linkedin-icon',
  Reddit: 'reddit-icon',
  'Hacker News': 'ycombinator',
  YouTube: 'youtube-icon',
  GitHub: 'github-icon',
  Pinterest: 'pinterest',
  TikTok: 'tiktok-icon',
  Telegram: 'telegram',
  ChatGPT: 'openai-icon',
  Perplexity: 'perplexity-icon',
  Wikipedia: 'wikipedia',
};

// A bare host is matched by its domain: the domain itself or any subdomain of it
const DOMAINS: Record<string, Brand> = {
  'google.com': 'google-icon',
  'bing.com': 'bing',
  'duckduckgo.com': 'duckduckgo',
  'baidu.com': 'baidu',
  'ecosia.org': 'ecosia',
  'search.brave.com': 'brave',
  'facebook.com': 'facebook',
  'instagram.com': 'instagram-icon',
  'x.com': 'x',
  'twitter.com': 'x',
  't.co': 'x',
  'linkedin.com': 'linkedin-icon',
  'reddit.com': 'reddit-icon',
  'ycombinator.com': 'ycombinator',
  'youtube.com': 'youtube-icon',
  'github.com': 'github-icon',
  'gitlab.com': 'gitlab-icon',
  'pinterest.com': 'pinterest',
  'tiktok.com': 'tiktok-icon',
  't.me': 'telegram',
  'chatgpt.com': 'openai-icon',
  'perplexity.ai': 'perplexity-icon',
  'wikipedia.org': 'wikipedia',
};

// The writer's browser and OS names (writer/useragent.py); Samsung Internet, Yandex Browser and
// ChromeOS, with no square logo, get the generic glyph
const BROWSERS: Record<string, Brand> = {
  Chrome: 'chrome',
  Edge: 'microsoft-edge',
  Firefox: 'firefox',
  Safari: 'safari',
  Opera: 'opera',
  Vivaldi: 'vivaldi-icon',
  Facebook: 'facebook',
  Instagram: 'instagram-icon',
};

const SYSTEMS: Record<string, Brand> = {
  Windows: 'microsoft-windows-icon',
  macOS: 'apple',
  iOS: 'apple',
  Android: 'android-icon',
  Linux: 'linux-tux',
};

// Object.hasOwn: a value such as "constructor" must not reach the prototype
function lookup(table: Record<string, Brand>, key: string): Brand | undefined {
  return Object.hasOwn(table, key) ? table[key] : undefined;
}

function domainMark(host: string): Brand | undefined {
  const labels = host.toLowerCase().split('.');
  for (let start = 0; start < labels.length - 1; start += 1) {
    const mark = lookup(DOMAINS, labels.slice(start).join('.'));
    if (mark) return mark;
  }
  return undefined;
}

export function sourceIcon(value: string): IconKey {
  if (value === 'Direct') return 'link';
  return lookup(SOURCES, value) ?? domainMark(value) ?? 'globe';
}

export function browserIcon(value: string): IconKey {
  return lookup(BROWSERS, value) ?? 'browser';
}

export function osIcon(value: string): IconKey {
  return lookup(SYSTEMS, value) ?? 'os';
}

// Each flag is its own asset file, never inlined, fetched only when a row shows it
const FLAGS = import.meta.glob<string>('/node_modules/flag-icons/flags/4x3/*.svg', {
  query: '?url&no-inline',
  import: 'default',
  eager: true,
});

export function flagUrl(code: string): string | null {
  const file = flagCode(code);
  if (file === null) return null;
  return FLAGS[`/node_modules/flag-icons/flags/4x3/${file}.svg`] ?? null;
}
