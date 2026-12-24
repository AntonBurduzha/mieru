const WIDTH = 88;
const HEIGHT = 24;
// Room for the stroke at the top and bottom
const PAD = 2;

// A row's daily values as one line, lowest to highest over the full height; decorative, since
// the row says its numbers in text
export function Sparkline({ values, down }: { values: number[]; down: boolean }) {
  if (values.length === 0) return null;
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const step = values.length > 1 ? WIDTH / (values.length - 1) : 0;
  const points = values
    .map((value, index) => {
      const y = HEIGHT - PAD - ((value - min) / span) * (HEIGHT - 2 * PAD);
      return `${(index * step).toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
      aria-hidden="true"
      className="block"
    >
      <polyline
        points={points}
        fill="none"
        strokeWidth={1.5}
        strokeLinejoin="round"
        className={down ? 'stroke-chart-2' : 'stroke-chart-1'}
      />
    </svg>
  );
}
