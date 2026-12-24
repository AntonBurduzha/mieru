import { ArrowDown, ArrowUp } from 'lucide-react';

import { cn } from '@/shared/lib/cn';

import { type ChangeMetric, changeText, changeTone, changeWords } from '../lib/change';

const TONE_CLASSES = { up: 'text-up', down: 'text-down', muted: 'text-muted-foreground' };

// The size beside the value, the direction in the arrow; a screen reader hears it in words,
// with no lead-in comma, since a browser's name joins flex items with a space
export function Change({
  metric,
  change,
  className,
}: {
  metric: ChangeMetric;
  change: number;
  className?: string;
}) {
  const { shown } = changeText(metric, change);
  const Arrow = change > 0 ? ArrowUp : ArrowDown;
  return (
    <span
      className={cn(
        'inline-flex items-baseline gap-[3px] font-mono text-xs',
        TONE_CLASSES[changeTone(metric, change)],
        className,
      )}
    >
      {change !== 0 && <Arrow className="size-3 self-center" strokeWidth={2.5} aria-hidden />}
      <span aria-hidden>{shown}</span>
      <span className="sr-only">{changeWords(metric, change)}</span>
    </span>
  );
}
