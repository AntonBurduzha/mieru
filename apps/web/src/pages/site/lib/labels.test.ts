import { describe, expect, it } from 'vitest';

import { comparisonPhrase, displayValue } from './labels';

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

describe('comparisonPhrase', () => {
  it('says "yesterday" for today', () => {
    expect(comparisonPhrase({ period: 'today' }, 24)).toBe('yesterday');
  });

  it('says "the day before" for yesterday', () => {
    expect(comparisonPhrase({ period: 'yesterday' }, 24)).toBe('the day before');
  });

  it('says "the day before" for a custom range of one day', () => {
    expect(comparisonPhrase({ period: 'custom', from: '2026-11-10', to: '2026-11-10' }, 24)).toBe(
      'the day before',
    );
  });

  it("counts the comparison's days for any other period", () => {
    expect(comparisonPhrase({ period: '7d' }, 7)).toBe('the previous 7 days');
    expect(comparisonPhrase({ period: '30d' }, 30)).toBe('the previous 30 days');
    expect(comparisonPhrase({ period: 'month' }, 22)).toBe('the previous 22 days');
    expect(comparisonPhrase({ period: 'custom', from: '2026-11-03', to: '2026-11-09' }, 7)).toBe(
      'the previous 7 days',
    );
  });
});
