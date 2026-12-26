import { describe, expect, it } from 'vitest';

import { makePoint, type TimeseriesPoint } from '@/test/handlers';

import { cardTrend } from './trend';

const POINTS: TimeseriesPoint[] = [
  makePoint('2026-11-14', {
    visitors: 12,
    visits: 15,
    pageviews: 40,
    bounce_rate: 33,
    visit_duration: 90,
  }),
  makePoint('2026-11-15', {
    visitors: 0,
    visits: 0,
    pageviews: 0,
    bounce_rate: 0,
    visit_duration: 0,
  }),
  makePoint('2026-11-16', {
    visitors: 30,
    visits: 31,
    pageviews: 88,
    bounce_rate: 25,
    visit_duration: 120,
  }),
];

describe("cardTrend: a card's trend", () => {
  it.each([
    ['visitors', [12, 0, 30]],
    ['visits', [15, 0, 31]],
    ['pageviews', [40, 0, 88]],
  ] as const)(
    'keep the zeros of the %s counts, a bucket with no visits included',
    (metric, want) => {
      expect(cardTrend(POINTS, metric)).toEqual(want);
    },
  );

  it('read a missing count as 0', () => {
    const points: TimeseriesPoint[] = [
      { date: '2026-11-14', visits: 4 },
      { date: '2026-11-15', visitors: null, visits: 2, pageviews: null },
    ];

    expect(cardTrend(points, 'visitors')).toEqual([0, 0]);
    expect(cardTrend(points, 'pageviews')).toEqual([0, 0]);
    expect(cardTrend(points, 'visits')).toEqual([4, 2]);
  });

  it.each([
    ['bounce_rate', [33, 0, 25]],
    ['visit_duration', [90, 0, 120]],
  ] as const)(
    'give %s a 0 where the bucket has no visits, as the chart does, and its value elsewhere',
    (metric, want) => {
      expect(cardTrend(POINTS, metric)).toEqual(want);
    },
  );

  it('draw a 0 bounce rate as 0, whether the bucket has visits or not', () => {
    const points = [
      makePoint('2026-11-14', { visits: 5, bounce_rate: 0, visit_duration: 0 }),
      makePoint('2026-11-15', { visits: 0, bounce_rate: 0, visit_duration: 0 }),
    ];

    expect(cardTrend(points, 'bounce_rate')).toEqual([0, 0]);
    expect(cardTrend(points, 'visit_duration')).toEqual([0, 0]);
  });

  it.each(['visitors', 'visits', 'pageviews', 'bounce_rate', 'visit_duration'] as const)(
    'give %s one entry per point, in the points\u2019 order',
    (metric) => {
      expect(cardTrend(POINTS, metric)).toHaveLength(POINTS.length);
      expect(cardTrend([], metric)).toEqual([]);
    },
  );

  it('leave the points as they were', () => {
    const before = structuredClone(POINTS);

    cardTrend(POINTS, 'bounce_rate');

    expect(POINTS).toEqual(before);
  });
});
