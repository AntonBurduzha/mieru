/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// Not `?raw`: Vitest turns every CSS import into an empty string. The cwd is apps/web
const rawCss = readFileSync(join(process.cwd(), 'src/app/styles.css'), 'utf8');

// docs/frontend.md "Visual design" "Colour", token by token
const LIGHT: Record<string, string> = {
  background: '#f6f7f9',
  card: '#ffffff',
  popover: '#ffffff',
  border: '#e3e6ea',
  input: '#e3e6ea',
  grid: '#eceef1',
  foreground: '#0e1014',
  'muted-foreground': '#5b626d',
  accent: '#f1f3f6',
  primary: 'oklch(73.3% 0.158 68.6)',
  'primary-hover': 'oklch(66.9% 0.148 65.8)',
  'primary-foreground': '#0d1117',
  'primary-text': 'oklch(53.6% 0.128 58.1)',
  tint: 'oklch(96% 0.03 78.8)',
  ring: 'oklch(53.6% 0.128 58.1)',
  up: '#16794a',
  down: '#c0352b',
  live: '#1f9d5a',
  'chart-1': 'oklch(73.3% 0.158 68.6)',
  'chart-2': '#5b626d',
};

const DARK: Record<string, string> = {
  background: '#0b0c0f',
  card: '#121419',
  popover: '#121419',
  border: '#23272e',
  input: '#23272e',
  grid: '#1b1e24',
  foreground: '#eceef2',
  'muted-foreground': '#9aa1ad',
  accent: '#181b21',
  primary: 'oklch(78.2% 0.158 72.3)',
  'primary-hover': 'oklch(82.3% 0.141 76.9)',
  'primary-foreground': '#0b0c0f',
  'primary-text': 'oklch(78.2% 0.158 72.3)',
  tint: 'oklch(25.5% 0.03 70)',
  ring: 'oklch(78.2% 0.158 72.3)',
  up: '#4cc38a',
  down: '#ff7b70',
  live: '#4cc38a',
  'chart-1': 'oklch(78.2% 0.158 72.3)',
  'chart-2': '#9aa1ad',
};

const TOKENS = Object.keys(LIGHT);

const RADII: Record<string, string> = {
  'radius-xs': '2px',
  'radius-sm': '3px',
  'radius-md': '4px',
  'radius-lg': '6px',
};

const css = rawCss.replace(/\/\*[\s\S]*?\*\//g, '');

/** The declarations of the first block that starts with `opener` (no nested braces in these). */
function block(opener: RegExp): Map<string, string> {
  const start = opener.exec(css);
  if (!start) return new Map();
  const open = css.indexOf('{', start.index);
  const close = css.indexOf('}', open);
  const body = css.slice(open + 1, close);
  const decls = new Map<string, string>();
  for (const [, name, value] of body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
    if (name && value) decls.set(name, value);
  }
  return decls;
}

const need = (palette: Record<string, string>, name: string) => palette[name] ?? '';

const norm = (value: string) => value.replace(/\s+/g, ' ').trim().toLowerCase();

/** A token's value as written, with a `var(--other)` followed to `other` in the same scope. */
function resolve(scope: Map<string, string>, name: string, depth = 0): string | undefined {
  const raw = scope.get(`--${name}`);
  if (raw === undefined) return undefined;
  const ref = /^var\(\s*--([\w-]+)\s*\)$/.exec(norm(raw));
  const target = ref?.[1];
  if (target && depth < 5) return resolve(scope, target, depth + 1);
  return norm(raw);
}

const root = block(/(^|[\s}])(:root)\s*\{/);
const dark = block(/(^|[\s}])\.dark\s*\{/);
const theme = block(/@theme\s+inline\s*\{/);

describe('the light tokens (:root)', () => {
  it.each(TOKENS)('--%s has its light value', (name) => {
    expect(resolve(root, name)).toBe(norm(need(LIGHT, name)));
  });
});

describe('the dark tokens (.dark)', () => {
  it.each(TOKENS)('--%s has its dark value', (name) => {
    expect(resolve(dark, name)).toBe(norm(need(DARK, name)));
  });
});

describe('the @theme inline mapping', () => {
  it.each(TOKENS)('--color-%s maps to var(--%s)', (name) => {
    expect(norm(theme.get(`--color-${name}`) ?? '')).toBe(`var(--${name})`);
  });
});

describe('the tokens that take palette values', () => {
  it.each([
    ['light', root, LIGHT],
    ['dark', dark, DARK],
  ] as const)('--destructive is --down in %s', (_theme, scope, palette) => {
    // the spec keeps --destructive as an alias of --down
    expect(scope.has('--destructive')).toBe(true);
    expect(resolve(scope, 'destructive')).toBe(norm(need(palette, 'down')));
  });

  it.each([
    ['light', root, LIGHT],
    ['dark', dark, DARK],
  ] as const)(
    '--warning, --muted and --secondary in %s are neutral surfaces',
    (_theme, scope, palette) => {
      // Never amber: each one that is still declared is a surface of the palette
      const surfaces = ['background', 'card', 'accent', 'border', 'grid'].map((n) =>
        norm(need(palette, n)),
      );
      const declared = ['warning', 'muted', 'secondary'].flatMap((name) => {
        const value = resolve(scope, name);
        return value === undefined ? [] : [[name, value] as const];
      });
      for (const [name, value] of declared) {
        expect(surfaces, `--${name} is ${value}`).toContain(value);
      }
    },
  );
});

describe('the radii', () => {
  it.each(Object.entries(RADII))('--%s is %s', (name, value) => {
    const declared = theme.get(`--${name}`) ?? root.get(`--${name}`);
    expect(norm(declared ?? '')).toBe(value);
  });
});

describe('the fonts', () => {
  it('--font-sans puts Geist first, then a system stack', () => {
    const value = norm(theme.get('--font-sans') ?? '');
    expect(value).toMatch(/^['"]geist['"],/);
    expect(value).toContain('ui-sans-serif');
    expect(value).toContain('system-ui');
    expect(value).toMatch(/sans-serif\b[^,]*(,|$)/);
  });

  it('--font-mono puts Geist Mono first, then a monospace stack', () => {
    const value = norm(theme.get('--font-mono') ?? '');
    expect(value).toMatch(/^['"]geist mono['"],/);
    expect(value).toContain('ui-monospace');
    expect(value).toContain('monospace');
  });

  it.each([
    ['Geist', 'geist-latin-wght-normal.woff2'],
    ['Geist Mono', 'geist-mono-latin-wght-normal.woff2'],
  ])('@font-face %s is self-hosted, swapped in', (family, file) => {
    const faces = [...css.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((m) => m[1] ?? '');
    const face = faces.find((body) =>
      new RegExp(`font-family:\\s*['"]${family}['"]\\s*;`, 'i').test(body),
    );
    expect(face, `an @font-face for ${family}`).toBeDefined();
    expect(face).toMatch(/font-display:\s*swap/);
    expect(face).toContain(file);
    expect(face).toMatch(/url\(\s*['"]?\.\/fonts\//);
    expect(face).not.toMatch(/https?:\/\//);
  });
});
