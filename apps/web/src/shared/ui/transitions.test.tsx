import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Button } from './button';
import { Tabs, TabsList, TabsTrigger } from './tabs';

// The properties a class list transitions: `transition-all` and `transition-colors` take the
// outline too, `transition-[a,b]` names its own
function transitioned(element: HTMLElement): string[] {
  return [...element.classList].flatMap((name) => {
    if (name === 'transition-all') return ['all'];
    if (name === 'transition-colors') return ['outline-color'];
    const listed = /^transition-\[(.+)\]$/.exec(name);
    return listed?.[1]?.split(',') ?? [];
  });
}

// Keyboard focus draws the base 2 px ring at once: an animated outline flashes a thicker dark
// one first
describe('controls with a transition', () => {
  it('never animate the focus outline: a button', () => {
    render(<Button>Save</Button>);

    const props = transitioned(screen.getByRole('button', { name: 'Save' }));
    expect(props.length).toBeGreaterThan(0);
    expect(props.filter((prop) => prop === 'all' || prop.startsWith('outline'))).toEqual([]);
  });

  it('never animate the focus outline: a tab', () => {
    render(
      <Tabs defaultValue="a">
        <TabsList>
          <TabsTrigger value="a">A</TabsTrigger>
        </TabsList>
      </Tabs>,
    );

    const props = transitioned(screen.getByRole('tab', { name: 'A' }));
    expect(props.length).toBeGreaterThan(0);
    expect(props.filter((prop) => prop === 'all' || prop.startsWith('outline'))).toEqual([]);
  });
});
