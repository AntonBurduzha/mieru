import { describe, expect, it } from 'vitest';

import { displayValue } from './labels';

describe('displayValue', () => {
  it('shows a country by its name, not its code', () => {
    expect(displayValue('country', 'DE')).toBe('Germany');
    expect(displayValue('country', 'UA')).toBe('Ukraine');
  });

  it('shows any other property by its value as stored', () => {
    expect(displayValue('source', 'DE')).toBe('DE');
    expect(displayValue('page', '/pricing')).toBe('/pricing');
    expect(displayValue('browser', 'Firefox')).toBe('Firefox');
  });
});
