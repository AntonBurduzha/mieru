import { AxisBottom, AxisLeft } from '@visx/axis'
import { curveMonotoneX } from '@visx/curve'
import { useParentSize } from '@visx/responsive'
import { scaleLinear } from '@visx/scale'
import { AreaClosed, LinePath } from '@visx/shape'
import { type KeyboardEvent, type PointerEvent, useState } from 'react'

export interface ChartPoint {
  /** The bucket as an axis tick: "Nov 3", "03:00". */
  tick: string
  /** The bucket in full, for the tooltip: "Nov 3", "Nov 3, 03:00". */
  bucket: string
  value: number
}

const HEIGHT = 240
const MARGIN = { top: 12, right: 16, bottom: 28, left: 48 }
const TICK_LABEL = { className: 'fill-muted-foreground text-[11px] tabular-nums' }

/**
 * An area chart of one metric, drawn with visx in SVG and coloured by the `--chart-1` token.
 * No animation. A pointer over it, or the arrow keys once it has focus, show one bucket's
 * exact value in a tooltip; a screen reader hears the same text.
 */
export function AreaChart({
  points,
  label,
  formatTick,
  formatValue,
}: {
  points: ChartPoint[]
  /** What the chart shows: "Unique visitors". */
  label: string
  formatTick: (value: number) => string
  formatValue: (value: number) => string
}) {
  const { parentRef, width } = useParentSize({ debounceTime: 50 })
  const [active, setActive] = useState<number | null>(null)
  const [fromKeyboard, setFromKeyboard] = useState(false)

  const innerWidth = Math.max(0, width - MARGIN.left - MARGIN.right)
  const innerHeight = HEIGHT - MARGIN.top - MARGIN.bottom
  const last = points.length - 1
  const xScale = scaleLinear<number>({ domain: [0, Math.max(last, 1)], range: [0, innerWidth] })
  const yMax = Math.max(1, ...points.map((p) => p.value))
  const yScale = scaleLinear<number>({ domain: [0, yMax], range: [innerHeight, 0], nice: true })
  // About one tick per 80 px, always the first and evenly after it
  const tickCount = Math.max(2, Math.min(points.length, Math.floor(innerWidth / 80)))
  const step = Math.max(1, Math.ceil(last / (tickCount - 1)))
  const tickValues = points.map((_, i) => i).filter((i) => i % step === 0)

  const x = (_: ChartPoint, i: number) => xScale(i)
  const y = (p: ChartPoint) => yScale(p.value)
  const shown = active === null ? undefined : points[active]

  function onPointerMove(event: PointerEvent<SVGRectElement>) {
    const box = event.currentTarget.getBoundingClientRect()
    const index = Math.round(xScale.invert(event.clientX - box.left))
    setFromKeyboard(false)
    setActive(Math.min(last, Math.max(0, index)))
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const moves: Record<string, (i: number) => number> = {
      ArrowLeft: (i) => i - 1,
      ArrowRight: (i) => i + 1,
      Home: () => 0,
      End: () => last,
    }
    const move = moves[event.key]
    if (move === undefined) return
    event.preventDefault()
    setFromKeyboard(true)
    setActive((i) => Math.min(last, Math.max(0, move(i ?? last))))
  }

  return (
    // A chart read with the arrow keys: focusable, with its own keys, as the WAI-ARIA
    // practices do for a composite without a fitting widget role
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      ref={parentRef}
      className="relative h-60 w-full rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      role="group"
      aria-label={`${label} chart. Use the arrow keys to read each point.`}
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      onKeyDown={onKeyDown}
      onFocus={() => {
        setFromKeyboard(true)
        setActive((i) => i ?? last)
      }}
      onBlur={() => {
        setActive(null)
      }}
    >
      {innerWidth > 0 && points.length > 0 && (
        <svg width={width} height={HEIGHT} aria-hidden className="overflow-visible">
          <g transform={`translate(${String(MARGIN.left)},${String(MARGIN.top)})`}>
            <AreaClosed
              data={points}
              x={x}
              y={y}
              yScale={yScale}
              curve={curveMonotoneX}
              className="fill-chart-1/20"
            />
            <LinePath
              data={points}
              x={x}
              y={y}
              curve={curveMonotoneX}
              className="fill-none stroke-chart-1"
              strokeWidth={2}
            />
            <AxisLeft
              scale={yScale}
              numTicks={4}
              tickFormat={(value) => formatTick(Number(value))}
              hideAxisLine
              hideTicks
              tickLabelProps={{ ...TICK_LABEL, textAnchor: 'end', dx: -4, dy: 4 }}
            />
            <AxisBottom
              top={innerHeight}
              scale={xScale}
              tickValues={tickValues}
              tickFormat={(value) => points[Number(value)]?.tick ?? ''}
              axisLineClassName="stroke-border"
              tickLineProps={{ className: 'stroke-border' }}
              tickLabelProps={{ ...TICK_LABEL, textAnchor: 'middle' }}
            />
            {shown !== undefined && active !== null && (
              <g className="pointer-events-none">
                <line
                  x1={xScale(active)}
                  x2={xScale(active)}
                  y1={0}
                  y2={innerHeight}
                  className="stroke-muted-foreground"
                  strokeDasharray="3 3"
                />
                <circle
                  cx={xScale(active)}
                  cy={yScale(shown.value)}
                  r={4}
                  className="fill-chart-1 stroke-background"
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
                setActive(null)
              }}
            />
          </g>
        </svg>
      )}
      {shown !== undefined && active !== null && (
        <div
          aria-hidden
          className="pointer-events-none absolute top-0 rounded-md border bg-popover px-2 py-1 text-xs whitespace-nowrap text-popover-foreground shadow-sm"
          style={{
            left: MARGIN.left + xScale(active),
            transform: `translateX(${active > last / 2 ? 'calc(-100% - 8px)' : '8px'})`,
          }}
        >
          <div className="text-muted-foreground">{shown.bucket}</div>
          <div className="font-medium tabular-nums">
            {label}: {formatValue(shown.value)}
          </div>
        </div>
      )}
      <span className="sr-only" aria-live="polite">
        {fromKeyboard && shown !== undefined
          ? `${shown.bucket}: ${formatValue(shown.value)} ${label.toLowerCase()}`
          : ''}
      </span>
    </div>
  )
}
