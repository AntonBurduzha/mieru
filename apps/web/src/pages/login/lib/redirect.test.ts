import { describe, expect, it } from 'vitest';

import { safeRedirect } from '@/pages/login';

describe('safeRedirect', () => {
  it.each(['/sites/1?period=7d', '/sites', '/settings', '/'])('keeps the path %s', (target) => {
    expect(safeRedirect(target)).toBe(target);
  });

  it.each([
    ['a protocol-relative URL', '//evil.example'],
    ['a backslash that browsers read as a slash', '/\\evil.example'],
    ['an absolute URL', 'https://evil.example'],
    ['a javascript: URL', 'javascript:alert(1)'],
    ['a relative path', 'sites/1'],
    ['an empty string', ''],
    // Browsers drop tabs and newlines from a URL, so these act as //evil.example
    ['a tab between the slashes', '/\t/evil.example'],
    ['a newline between the slashes', '/\n/evil.example'],
  ])('turns %s into /', (_name, target) => {
    expect(safeRedirect(target)).toBe('/');
  });

  it.each([
    ['undefined', undefined],
    ['null', null],
    ['a number', 42],
    ['an array holding a path', ['/sites']],
    ['an object', { to: '/sites' }],
  ])('turns %s into /', (_name, target) => {
    expect(safeRedirect(target)).toBe('/');
  });
});
