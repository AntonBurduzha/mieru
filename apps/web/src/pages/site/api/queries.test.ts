import { keepPreviousData } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';

import { dashboardSearch, statsParams } from '../model/search';
import { aggregateQuery, timeseriesQuery } from './queries';

const PARAMS = statsParams(dashboardSearch.parse({ period: '7d', source: 'Google' }));

describe('the stats queries', () => {
  it('key the aggregate by site, kind and parameters', () => {
    expect(aggregateQuery(12, PARAMS).queryKey).toEqual(['stats', 12, 'aggregate', PARAMS]);
  });

  it('key the timeseries by site, kind and parameters', () => {
    expect(timeseriesQuery(12, PARAMS).queryKey).toEqual(['stats', 12, 'timeseries', PARAMS]);
  });

  it.each([
    ['aggregate', aggregateQuery],
    ['timeseries', timeseriesQuery],
  ])(
    'keep the %s fresh for 30 s, and the previous data on screen while the next loads',
    (_kind, query) => {
      const options = query(12, PARAMS);

      expect(options.staleTime).toBe(30_000);
      expect(options.placeholderData).toBe(keepPreviousData);
    },
  );
});
