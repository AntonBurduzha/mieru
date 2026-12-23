import { describe, expect, it } from 'vitest';

import { browserIcon, flagUrl, osIcon, sourceIcon } from './icons';

// A brand's key may be a simple-icons slug ('google', or its export 'siGoogle') or an svg-logos
// name ('google-icon', 'microsoft-edge'); compare them by the brand alone
const SAME_BRAND: Record<string, string> = {
  chrome: 'googlechrome',
  linuxtux: 'linux',
  chatgpt: 'openai',
};

function mark(key: string): string {
  const brand = key
    .replace(/^si(?=[A-Z])/, '')
    .toLowerCase()
    .replace(/[^a-z0-9]/g, '')
    .replace(/icon$/, '')
    .replace(/^microsoft/, '');
  return SAME_BRAND[brand] ?? brand;
}

const GENERIC = ['globe', 'link', 'browser', 'os'];

describe('sourceIcon', () => {
  it.each([
    ['Google', 'google'],
    ['DuckDuckGo', 'duckduckgo'],
    ['Baidu', 'baidu'],
    ['Ecosia', 'ecosia'],
    ['Brave Search', 'brave'],
    ['Facebook', 'facebook'],
    ['Instagram', 'instagram'],
    ['X', 'x'],
    ['Reddit', 'reddit'],
    ['Hacker News', 'ycombinator'],
    ['GitHub', 'github'],
    ['YouTube', 'youtube'],
    ['Pinterest', 'pinterest'],
    ['TikTok', 'tiktok'],
    ['Telegram', 'telegram'],
    ['Bing', 'bing'],
    ['LinkedIn', 'linkedin'],
    ['ChatGPT', 'openai'],
  ])('gives the writer\'s name "%s" its mark', (value, slug) => {
    expect(mark(sourceIcon(value))).toBe(slug);
  });

  it('gives Direct the link glyph', () => {
    expect(sourceIcon('Direct')).toBe('link');
  });

  it.each(['news.example', 'newsletter', 'Some Blog', ''])(
    'gives the unknown source %j the globe',
    (value) => {
      expect(sourceIcon(value)).toBe('globe');
    },
  );

  it.each([
    ['gitlab.com', 'gitlab'],
    ['github.com', 'github'],
    ['gist.github.com', 'github'],
    ['news.ycombinator.com', 'ycombinator'],
    ['reddit.com', 'reddit'],
    ['old.reddit.com', 'reddit'],
    ['m.facebook.com', 'facebook'],
    ['duckduckgo.com', 'duckduckgo'],
    ['t.co', 'x'],
  ])('gives the bare host %s the mark of its domain suffix', (host, slug) => {
    expect(mark(sourceIcon(host))).toBe(slug);
  });

  it.each(['notgithub.com', 'github.com.example', 'githubcom', 'evil-reddit.com'])(
    'gives %s the globe: a suffix must start at a dot',
    (host) => {
      expect(sourceIcon(host)).toBe('globe');
    },
  );

  it.each(['Yahoo', 'Yandex'])('gives %s, a wordmark with no square logo, the globe', (value) => {
    expect(sourceIcon(value)).toBe('globe');
  });

  it('gives Bing, LinkedIn and ChatGPT each their own logo, not the globe or one another', () => {
    const keys = ['Bing', 'LinkedIn', 'ChatGPT', 'Google'].map(sourceIcon);
    expect(new Set(keys).size).toBe(4);
    for (const key of keys) expect(GENERIC).not.toContain(key);
  });

  it('keeps Direct apart from a host', () => {
    expect(sourceIcon('direct.example')).toBe('globe');
  });
});

describe('browserIcon', () => {
  it.each([
    ['Chrome', 'googlechrome'],
    ['Firefox', 'firefox'],
    ['Safari', 'safari'],
    ['Opera', 'opera'],
    ['Vivaldi', 'vivaldi'],
    ['Facebook', 'facebook'],
    ['Instagram', 'instagram'],
    ['Edge', 'edge'],
  ])('gives the writer\'s browser "%s" its mark', (value, slug) => {
    expect(mark(browserIcon(value))).toBe(slug);
  });

  it.each(['Samsung Internet', 'Yandex Browser'])(
    'gives %s, a brand with no square logo, the generic glyph',
    (value) => {
      expect(browserIcon(value)).toBe('browser');
    },
  );

  it("gives Edge its own logo, not the generic glyph or Chrome's", () => {
    expect(browserIcon('Edge')).not.toBe('browser');
    expect(browserIcon('Edge')).not.toBe(browserIcon('Chrome'));
  });

  it.each(['Netscape', 'Lynx', ''])('gives the unknown browser %j the generic glyph', (value) => {
    expect(browserIcon(value)).toBe('browser');
  });
});

describe('osIcon', () => {
  it.each([
    ['Linux', ['linux']],
    ['Android', ['android']],
    ['macOS', ['apple', 'macos']],
    ['iOS', ['apple', 'ios']],
    ['Windows', ['windows']],
  ])('gives the writer\'s OS "%s" its mark', (value, slugs) => {
    expect(slugs).toContain(mark(osIcon(value)));
  });

  it('gives ChromeOS, a brand with no square logo, the generic glyph', () => {
    expect(osIcon('ChromeOS')).toBe('os');
  });

  it("gives Windows its own logo, not the generic glyph or Linux's", () => {
    expect(osIcon('Windows')).not.toBe('os');
    expect(osIcon('Windows')).not.toBe(osIcon('Linux'));
  });

  it.each(['Plan 9', 'Haiku', ''])('gives the unknown OS %j the generic glyph', (value) => {
    expect(osIcon(value)).toBe('os');
  });
});

describe('the generic glyphs', () => {
  it('never stand in for a known name', () => {
    expect(GENERIC).not.toContain(sourceIcon('Google'));
    expect(GENERIC).not.toContain(browserIcon('Chrome'));
    expect(GENERIC).not.toContain(osIcon('Linux'));
  });
});

describe('flagUrl', () => {
  it('gives DE the url of its svg file', () => {
    expect(flagUrl('DE')).toMatch(/(^|\/)de(-[\w-]+)?\.svg(\?.*)?$/);
  });

  it('gives each country its own file', () => {
    const urls = ['DE', 'NL', 'UA', 'US'].map(flagUrl);
    expect(new Set(urls).size).toBe(4);
    expect(urls[1]).toMatch(/(^|\/)nl(-[\w-]+)?\.svg(\?.*)?$/);
  });

  it('gives no flag to ZZ, an unknown country', () => {
    expect(flagUrl('ZZ')).toBeNull();
  });

  it('gives no flag to zz either', () => {
    expect(flagUrl('zz')).toBeNull();
  });

  it.each(['', 'D', 'DEU', 'de', 'De', 'D1', '12', ' DE', 'DE ', 'É', 'ÉU', '@['])(
    'gives no flag to %j, not two letters A-Z',
    (code) => {
      expect(flagUrl(code)).toBeNull();
    },
  );
});
