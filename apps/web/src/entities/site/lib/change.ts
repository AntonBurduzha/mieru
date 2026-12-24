import { formatDuration } from '@/shared/lib/format';

/** A metric a change is given for, as the stats API names it. */
export type ChangeMetric = 'visitors' | 'visits' | 'pageviews' | 'bounce_rate' | 'visit_duration';

type Tone = 'up' | 'down' | 'muted';

// A change is good when it rises, but for bounce rate, where a fall is good
export function changeTone(metric: ChangeMetric, change: number): Tone {
  if (change === 0) return 'muted';
  return change > 0 !== (metric === 'bounce_rate') ? 'up' : 'down';
}

// A change's size, never signed: the arrow and the words give its direction
export function changeText(
  metric: ChangeMetric,
  change: number,
): { shown: string; spoken: string } {
  const size = Math.abs(change);
  if (metric === 'bounce_rate') {
    return {
      shown: `${String(size)} pts`,
      spoken: `${String(size)} point${size === 1 ? '' : 's'}`,
    };
  }
  const shown = metric === 'visit_duration' ? formatDuration(size) : `${String(size)}%`;
  return { shown, spoken: shown };
}

// The change in words, as a screen reader hears it: "up 12% on the previous period"
export function changeWords(metric: ChangeMetric, change: number): string {
  if (change === 0) return 'unchanged on the previous period';
  const { spoken } = changeText(metric, change);
  return `${change > 0 ? 'up' : 'down'} ${spoken} on the previous period`;
}
