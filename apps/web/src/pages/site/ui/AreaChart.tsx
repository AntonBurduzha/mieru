import { AxisBottom, AxisLeft } from '@visx/axis';
import { curveLinear } from '@visx/curve';
import { useParentSize } from '@visx/responsive';
import { scaleLinear } from '@visx/scale';
import { AreaClosed, LinePath } from '@visx/shape';
import { type KeyboardEvent, type PointerEvent, useState } from 'react';

export interface ChartPoint {
  tick: string;
  bucket: string;
  value: number;
}

// A 240 px plot, the y labels in a 34 px column beside it, the x labels in a 26 px row under it
const HEIGHT = 274;
const MARGIN = { top: 8, right: 0, bottom: 26, left: 44 };
const TICK_LABEL = { className: 'fill-muted-foreground font-mono text-[11px]' };

export function AreaChart({
  points,
  previous,
  label,
  formatTick,
  formatValue,
}: {
  points: ChartPoint[];
  /** The previous period's values, paired with `points` by index, drawn dashed under them. */
  previous?: number[];
  label: string;
  formatTick: (value: number) => string;
  formatValue: (value: number) => string;
}) {
  const { parentRef, width } = useParentSize({ debounceTime: 50 });
  const [active, setActive] = useState<number | null>(null);
  const [fromKeyboard, setFromKeyboard] = useState(false);

  const innerWidth = Math.max(0, width - MARGIN.left - MARGIN.right);
  const innerHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const last = points.length - 1;
  const xScale = scaleLinear<number>({ domain: [0, Math.max(last, 1)], range: [0, innerWidth] });
  const yMax = Math.max(1, ...points.map((p) => p.value), ...(previous ?? []));
  // Niced to the four ticks, so the top gridline is the top label's
  const yScale = scaleLinear<number>({ domain: [0, yMax], range: [innerHeight, 0], nice: 4 });
  const tickCount = Math.max(2, Math.min(points.length, Math.floor(innerWidth / 200)));
  const step = Math.max(1, Math.ceil(last / (tickCount - 1)));
  const tickValues = endingAt(
    points.map((_, i) => i).filter((i) => i % step === 0),
    last,
    step,
  );
  const gridValues = yScale.ticks(4).filter((value) => value > 0);

  const x = (_: ChartPoint, i: number) => xScale(i);
  const y = (p: ChartPoint) => yScale(p.value);
  const shown = active === null ? undefined : points[active];
  const shownBefore = active === null ? undefined : previous?.[active];

  function onPointerMove(event: PointerEvent<SVGRectElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.round(xScale.invert(event.clientX - box.left));
    setFromKeyboard(false);
    setActive(Math.min(last, Math.max(0, index)));
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const moves: Record<string, (i: number) => number> = {
      ArrowLeft: (i) => i - 1,
      ArrowRight: (i) => i + 1,
      Home: () => 0,
      End: () => last,
    };
    const move = moves[event.key];
    if (move === undefined) return;
    event.preventDefault();
    setFromKeyboard(true);
    setActive((i) => Math.min(last, Math.max(0, move(i ?? last))));
  }

  return (
    // Focusable with its own arrow keys, as WAI-ARIA does for a composite with no widget role
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      ref={parentRef}
      className="relative h-[274px] w-full rounded-md"
      role="group"
      aria-label={`${label} chart. Use the arrow keys to read each point.`}
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      onKeyDown={onKeyDown}
      onFocus={() => {
        setFromKeyboard(true);
        setActive((i) => i ?? last);
      }}
      onBlur={() => {
        setActive(null);
      }}
    >
      {innerWidth > 0 && points.length > 0 && (
        <svg width={width} height={HEIGHT} aria-hidden className="overflow-visible">
          <g transform={`translate(${String(MARGIN.left)},${String(MARGIN.top)})`}>
            {gridValues.map((value) => (
              <line
                key={value}
                x2={innerWidth}
                y1={yScale(value)}
                y2={yScale(value)}
                className="stroke-grid"
              />
            ))}
            <AreaClosed
              data={points}
              x={x}
              y={y}
              yScale={yScale}
              curve={curveLinear}
              className="fill-chart-1/12 dark:fill-chart-1/7"
            />
            {previous !== undefined && (
              <LinePath
                data={previous}
                x={(_, i) => xScale(i)}
                y={(value) => yScale(value)}
                curve={curveLinear}
                className="fill-none stroke-chart-2"
                strokeOpacity={0.7}
                strokeWidth={1.25}
                strokeDasharray="4 4"
              />
            )}
            <LinePath
              data={points}
              x={x}
              y={y}
              curve={curveLinear}
              className="fill-none stroke-chart-1"
              strokeWidth={2}
              strokeLinejoin="round"
            />
            <AxisLeft
              scale={yScale}
              numTicks={4}
              tickFormat={(value) => formatTick(Number(value))}
              hideAxisLine
              hideTicks
              tickLabelProps={{ ...TICK_LABEL, textAnchor: 'end', dx: -10, dy: 4 }}
            />
            <AxisBottom
              top={innerHeight}
              scale={xScale}
              tickValues={tickValues}
              tickFormat={(value) => points[Number(value)]?.tick ?? ''}
              axisLineClassName="stroke-border"
              hideTicks
              // The first label starts at the left edge and the last ends at the right one
              tickLabelProps={(value) => ({
                ...TICK_LABEL,
                dy: 4,
                textAnchor: value === 0 ? 'start' : value === last ? 'end' : 'middle',
              })}
            />
            {shown !== undefined && active !== null && (
              <g className="pointer-events-none">
                <line
                  x1={xScale(active)}
                  x2={xScale(active)}
                  y1={0}
                  y2={innerHeight}
                  className="stroke-muted-foreground opacity-35"
                />
                <circle
                  cx={xScale(active)}
                  cy={yScale(shown.value)}
                  r={4}
                  className="fill-card stroke-chart-1"
                  strokeWidth={2}
                />
              </g>
            )}
            <rect
              width={innerWidth}
              height={innerHeight}
              fill="transparent"
              onPointerMove={onPointerMove}
              onPointerLeave={() => {
                setActive(null);
              }}
            />
          </g>
        </svg>
      )}
      {shown !== undefined && active !== null && (
        <div
          aria-hidden
          className="pointer-events-none absolute top-1/2 rounded-md bg-foreground px-2.5 py-2 text-xs leading-[1.35] whitespace-nowrap text-card shadow-lg"
          style={{
            left: MARGIN.left + xScale(active),
            transform: `translate(${active > last / 2 ? 'calc(-100% - 12px)' : '12px'}, -50%)`,
          }}
        >
          <div className="opacity-70">{shown.bucket}</div>
          <div className="tabular-nums">
            <span>
              {label}: {formatValue(shown.value)}
            </span>
            {shownBefore !== undefined && (
              <span className="font-mono opacity-70"> · prev {formatValue(shownBefore)}</span>
            )}
          </div>
        </div>
      )}
      <span className="sr-only" aria-live="polite">
        {fromKeyboard && shown !== undefined
          ? `${shown.bucket}: ${formatValue(shown.value)} ${label.toLowerCase()}${
              shownBefore === undefined ? '' : `, previous ${formatValue(shownBefore)}`
            }`
          : ''}
      </span>
    </div>
  );
}

// The last bucket always has its label; one too close before it gives way
function endingAt(ticks: number[], last: number, step: number): number[] {
  const before = ticks.at(-1) ?? 0;
  if (before === last) return ticks;
  return last - before < step / 2 && ticks.length > 1
    ? [...ticks.slice(0, -1), last]
    : [...ticks, last];
}
