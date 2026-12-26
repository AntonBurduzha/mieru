import type { TimeseriesPoint } from '../api/queries';
import type { Metric } from '../model/search';

export function cardTrend(points: TimeseriesPoint[], metric: Metric): number[] {
  return points.map((point) => point[metric] ?? 0);
}
