import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Sparkline } from './Sparkline';

type Point = { x: number; y: number };

function at<T>(items: readonly T[], index: number): T {
  const item = items[index];
  if (item === undefined) throw new Error(`no item at index ${String(index)}`);
  return item;
}

function polylinesOf(container: HTMLElement): SVGPolylineElement[] {
  return Array.from(container.querySelectorAll('polyline'));
}

function pointsOf(line: SVGPolylineElement): Point[] {
  const raw = line.getAttribute('points') ?? '';
  return raw
    .trim()
    .split(/\s+/)
    .map((pair) => {
      const [x, y] = pair.split(',').map(Number);
      return { x: x ?? Number.NaN, y: y ?? Number.NaN };
    });
}

function runsOf(container: HTMLElement): Point[][] {
  return polylinesOf(container).map(pointsOf);
}

function draw(values: (number | null)[], width = 100, height = 24, className = 'stroke-test') {
  const { container } = render(
    <Sparkline values={values} width={width} height={height} className={className} />,
  );
  return container;
}

describe('the sparkline', () => {
  it('draws one polyline for values without a gap', () => {
    const runs = runsOf(draw([3, 7, 5, 9]));
    expect(runs).toHaveLength(1);
    expect(at(runs, 0)).toHaveLength(4);
  });

  it('spreads the values over the width and min to max over the height minus 2 px padding', () => {
    const points = at(runsOf(draw([0, 5, 10], 100, 24)), 0);
    expect(points.map((p) => p.x)).toEqual([0, 50, 100]);
    // The lowest value sits 2 px above the bottom, the highest 2 px under the top
    expect(at(points, 0).y).toBeCloseTo(22, 1);
    expect(at(points, 1).y).toBeCloseTo(12, 1);
    expect(at(points, 2).y).toBeCloseTo(2, 1);
  });

  it('puts a flat series on the bottom line', () => {
    const points = at(runsOf(draw([4, 4, 4], 60, 20)), 0);
    expect(points.map((p) => p.y)).toEqual([18, 18, 18]);
  });

  it('draws one polyline per run around a null, the gap keeping its x', () => {
    const runs = runsOf(draw([1, 2, null, 4, 8], 80, 24));
    expect(runs).toHaveLength(2);
    // Five values over 80 px: a step of 20, so the null at index 2 (x 40) is skipped
    expect(at(runs, 0).map((p) => p.x)).toEqual([0, 20]);
    expect(at(runs, 1).map((p) => p.x)).toEqual([60, 80]);
  });

  it('scales the runs on one shared min and max', () => {
    const runs = runsOf(draw([0, null, 10], 100, 24));
    expect(at(at(runs, 0), 0).y).toBeCloseTo(22, 1);
    expect(at(at(runs, 1), 0).y).toBeCloseTo(2, 1);
  });

  it('draws a lone value as a polyline of that point twice', () => {
    const runs = runsOf(draw([5, null, 2, 6], 90, 24));
    expect(runs).toHaveLength(2);
    const lone = at(runs, 0);
    expect(lone).toHaveLength(2);
    expect(at(lone, 0)).toEqual(at(lone, 1));
    expect(at(lone, 0).x).toBe(0);
  });

  it('draws a series of one value as one lone point', () => {
    const runs = runsOf(draw([3], 100, 24));
    expect(runs).toHaveLength(1);
    const points = at(runs, 0);
    expect(points).toHaveLength(2);
    expect(at(points, 0)).toEqual(at(points, 1));
  });

  it('renders nothing for no values', () => {
    const { container } = render(<Sparkline values={[]} width={100} height={24} className="x" />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when every value is 0 or null', () => {
    expect(draw([0, 0, 0])).toBeEmptyDOMElement();
    expect(draw([0, null, 0])).toBeEmptyDOMElement();
  });

  it('renders nothing when every value is null', () => {
    const { container } = render(
      <Sparkline values={[null, null, null]} width={100} height={24} className="x" />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('is hidden from assistive technology and has the given size', () => {
    const svg = draw([1, 2, 3], 48, 18).querySelector('svg');
    expect(svg).not.toBeNull();
    expect(svg).toHaveAttribute('aria-hidden', 'true');
    expect(svg).toHaveAttribute('width', '48');
    expect(svg).toHaveAttribute('height', '18');
    expect(svg).toHaveAttribute('viewBox', '0 0 48 18');
    expect(svg).toHaveClass('block');
  });

  it('puts the className and the stroke style on each polyline', () => {
    const lines = polylinesOf(draw([1, null, 2, 3, null, 4], 100, 24, 'stroke-primary'));
    expect(lines).toHaveLength(3);
    for (const line of lines) {
      expect(line).toHaveClass('stroke-primary');
      expect(line).toHaveAttribute('fill', 'none');
      expect(line).toHaveAttribute('stroke-width', '1.5');
      expect(line).toHaveAttribute('stroke-linejoin', 'round');
      expect(line).toHaveAttribute('stroke-linecap', 'round');
    }
  });
});
