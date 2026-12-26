// Room for the stroke at the top and bottom
const PAD = 2;

// A null breaks the line; a lone value is drawn as its point twice, which the round cap makes a dot
export function Sparkline({
  values,
  width,
  height,
  className,
}: {
  values: (number | null)[];
  width: number;
  height: number;
  className: string;
}) {
  const present = values.filter((value) => value !== null);
  if (present.every((value) => value === 0)) return null;
  const min = Math.min(...present);
  const span = Math.max(...present) - min || 1;
  const step = values.length > 1 ? width / (values.length - 1) : 0;

  const runs: string[][] = [];
  let run: string[] = [];
  values.forEach((value, index) => {
    if (value === null) {
      if (run.length > 0) runs.push(run);
      run = [];
      return;
    }
    const y = height - PAD - ((value - min) / span) * (height - 2 * PAD);
    run.push(`${(index * step).toFixed(1)},${y.toFixed(1)}`);
  });
  if (run.length > 0) runs.push(run);

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${String(width)} ${String(height)}`}
      aria-hidden="true"
      className="block"
    >
      {runs.map((points) => (
        <polyline
          key={points[0]}
          points={(points.length === 1 ? [...points, ...points] : points).join(' ')}
          fill="none"
          strokeWidth={1.5}
          strokeLinejoin="round"
          strokeLinecap="round"
          className={className}
        />
      ))}
    </svg>
  );
}
