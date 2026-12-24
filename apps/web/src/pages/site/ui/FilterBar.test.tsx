import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import {
  BREAKDOWN_ROWS,
  cardsLoaded,
  findCard,
  lastQuery,
  renderDashboard,
  searchOf,
} from '@/test/dashboard';
import {
  type BreakdownAnswer,
  type BreakdownItem,
  type BreakdownProperty,
  internalError,
} from '@/test/handlers';
import { reading } from '@/test/text';

import { FILTER_LABELS } from '../lib/labels';
import { FILTER_PARAMS } from '../model/search';

describe('the filter bar', () => {
  it('shows one chip per filter, with the country named', async () => {
    renderDashboard('/sites/1?source=Google&country=DE');

    expect(await screen.findByText(reading('Source is Google'))).toBeInTheDocument();
    expect(screen.getByText(reading('Country is Germany'))).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Remove filter: Country is Germany' }),
    ).toBeInTheDocument();
  });

  it('draws the property and operator muted and the value stressed', async () => {
    renderDashboard('/sites/1?country=DE');

    const chip = await screen.findByText(reading('Country is Germany'));
    const lead = within(chip).getByText('Country is');
    const value = within(chip).getByText('Germany');
    expect(lead).not.toContainElement(value);
    expect(lead).toHaveClass('text-muted-foreground');
    expect(value).toHaveClass('font-medium', 'text-foreground');
    // The full label stays the chip's tooltip for a value cut short
    expect(chip).toHaveAttribute('title', 'Country is Germany');
  });

  it("asks the API for the URL's filters", async () => {
    const { aggregates, timeseries } = renderDashboard('/sites/1?country=DE&source=Google');

    await waitFor(() => {
      expect(lastQuery(aggregates).get('filters')).toBe('source==Google;country==DE');
      expect(lastQuery(timeseries).get('filters')).toBe('source==Google;country==DE');
    });
  });

  it('removes the filter from the URL and the stats when its × is clicked', async () => {
    const { router, user, aggregates } = renderDashboard(
      '/sites/1?period=7d&source=Google&country=DE',
    );

    await user.click(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    );

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ period: '7d', country: 'DE' });
    });
    expect(screen.queryByText(reading('Source is Google'))).not.toBeInTheDocument();
    expect(screen.getByText(reading('Country is Germany'))).toBeInTheDocument();
    await waitFor(() => {
      expect(lastQuery(aggregates).get('filters')).toBe('country==DE');
    });
  });

  it('asks for no filters once the last chip is removed', async () => {
    const { router, user, aggregates } = renderDashboard('/sites/1?source=Google');

    await user.click(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    );

    await waitFor(() => {
      expect(searchOf(router).has('source')).toBe(false);
    });
    await waitFor(() => {
      expect(lastQuery(aggregates).has('filters')).toBe(false);
    });
  });

  it('shows no chips without filters', async () => {
    renderDashboard('/sites/1');

    expect(await within(await findCard('visitors')).findByText('845')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Remove filter/ })).not.toBeInTheDocument();
  });

  it("drops a value the API's filters can't carry, there and in the URL", async () => {
    const long = `/${'a'.repeat(2000)}`;
    const { router, aggregates } = renderDashboard(`/sites/1?source=a%3Bb&page=${long}&country=DE`);

    await waitFor(() => {
      expect(lastQuery(aggregates).get('filters')).toBe('country==DE');
    });
    expect(screen.queryByText(/^Source is/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Page is/)).not.toBeInTheDocument();
    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ country: 'DE' });
    });
  });

  it('drops from and to that the period leaves out, from the URL too', async () => {
    const { router, aggregates } = renderDashboard(
      '/sites/1?period=7d&from=2026-11-03&to=2026-11-10',
    );

    await waitFor(() => {
      expect(lastQuery(aggregates).get('period')).toBe('7d');
    });
    await waitFor(() => {
      expect(Object.fromEntries(searchOf(router))).toEqual({ period: '7d' });
    });
  });

  it('moves the focus to the next chip, then to the heading, as chips are removed', async () => {
    const { user } = renderDashboard('/sites/1?source=Google&country=DE');

    await user.click(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    );

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Remove filter: Country is Germany' }),
      ).toHaveFocus();
    });

    await user.click(screen.getByRole('button', { name: 'Remove filter: Country is Germany' }));

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1, name: 'alpha.example' })).toHaveFocus();
    });
  });
});

// The menu asks for a property's first 100 values; the panels ask for 10, and keep their rows
const VALUES_LIMIT = '100';

function menuValues(values: BreakdownAnswer): BreakdownAnswer {
  return (property, query) =>
    query.get('limit') === VALUES_LIMIT
      ? typeof values === 'function'
        ? values(property, query)
        : values
      : BREAKDOWN_ROWS[property];
}

function forProperty(property: BreakdownProperty, items: BreakdownItem[]): BreakdownAnswer {
  return menuValues((asked) => (asked === property ? items : []));
}

type Dashboard = ReturnType<typeof renderDashboard>;

async function openMenu({ user }: Dashboard): Promise<HTMLElement> {
  await user.click(await screen.findByRole('button', { name: 'Add filter' }));
  return screen.findByRole('menu');
}

function propertyNames(menu: HTMLElement): string[] {
  return within(menu)
    .getAllByRole('menuitem')
    .map((item) => item.textContent.trim());
}

async function openProperty(view: Dashboard, label: string): Promise<HTMLElement> {
  await openMenu(view);
  await view.user.click(await screen.findByRole('menuitem', { name: label }));
  return screen.findByRole('menu', { name: label });
}

// jsdom has no pointer geometry, so a mouse move onto a submenu's item closes the submenu before
// the click lands (Radix's grace area): a click event picks the item as the real one would
function pick(item: HTMLElement): void {
  fireEvent.click(item);
}

function valuesRequests(view: Dashboard) {
  return view.breakdowns.filter(({ query }) => query.get('limit') === VALUES_LIMIT);
}

describe('the Add filter menu', () => {
  it('shows the Filters label and the Add filter button with no filter set', async () => {
    renderDashboard('/sites/1');

    expect(await screen.findByText('Filters')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Add filter' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Remove filter/ })).not.toBeInTheDocument();
  });

  it('keeps the Add filter button after the chips', async () => {
    renderDashboard('/sites/1?source=Google');

    const chip = await screen.findByRole('button', { name: 'Remove filter: Source is Google' });
    const button = await screen.findByRole('button', { name: 'Add filter' });
    expect(chip.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('lists every property by its label when nothing is filtered', async () => {
    const view = renderDashboard('/sites/1');

    const menu = await openMenu(view);

    expect(propertyNames(menu).toSorted()).toEqual(Object.values(FILTER_LABELS).toSorted());
  });

  it('leaves out the properties that are already filtered', async () => {
    const view = renderDashboard('/sites/1?source=Google&country=DE');
    await screen.findByText(reading('Source is Google'));

    const menu = await openMenu(view);

    const names = propertyNames(menu);
    expect(names).toHaveLength(FILTER_PARAMS.length - 2);
    expect(names).not.toContain('Source');
    expect(names).not.toContain('Country');
    expect(names).toContain('UTM source');
    expect(names).toContain('OS');
  });

  it('writes nothing to the URL while the menu and a property are open', async () => {
    const view = renderDashboard('/sites/1?period=7d');
    await cardsLoaded();
    const before = searchOf(view.router).toString();

    await openProperty(view, 'Source');
    await within(screen.getByRole('menu', { name: 'Source' })).findByRole('menuitem', {
      name: 'Google',
    });

    expect(searchOf(view.router).toString()).toBe(before);
  });

  it('loads no values before a property is opened', async () => {
    const view = renderDashboard('/sites/1');
    await cardsLoaded();

    await openMenu(view);

    expect(valuesRequests(view)).toEqual([]);
  });

  it("loads the opened property's first 100 values, under the current view", async () => {
    const view = renderDashboard('/sites/1?period=7d&country=DE', {
      breakdown: menuValues([
        { value: 'Google', count: 430 },
        { value: 'Direct', count: 210 },
        { value: 'news.example', count: 95 },
      ]),
    });

    const sub = await openProperty(view, 'Source');

    for (const name of ['Google', 'Direct', 'news.example']) {
      expect(await within(sub).findByRole('menuitem', { name })).toBeInTheDocument();
    }
    const requests = valuesRequests(view);
    expect(requests.length).toBeGreaterThan(0);
    for (const { query } of requests) {
      expect(query.get('property')).toBe('source');
      expect(query.get('period')).toBe('7d');
      expect(query.get('filters')).toBe('country==DE');
    }
  });

  it('adds the picked value to the URL, keeps the rest, and closes the menu', async () => {
    const view = renderDashboard('/sites/1?period=7d&country=DE', {
      breakdown: forProperty('source', [
        { value: 'Google', count: 430 },
        { value: 'Direct', count: 210 },
      ]),
    });

    const sub = await openProperty(view, 'Source');
    pick(await within(sub).findByRole('menuitem', { name: 'Google' }));

    await waitFor(() => {
      expect(Object.fromEntries(searchOf(view.router))).toEqual({
        period: '7d',
        country: 'DE',
        source: 'Google',
      });
    });
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Source is Google' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(lastQuery(view.aggregates).get('filters')).toBe('source==Google;country==DE');
    });
    await waitFor(() => {
      expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    });
  });

  it('shows a country by its name and writes its code to the URL', async () => {
    const view = renderDashboard('/sites/1', {
      breakdown: forProperty('country', [
        { value: 'DE', count: 220 },
        { value: 'ZZ', count: 11 },
      ]),
    });

    const sub = await openProperty(view, 'Country');
    expect(await within(sub).findByRole('menuitem', { name: 'Unknown' })).toBeInTheDocument();
    pick(await within(sub).findByRole('menuitem', { name: 'Germany' }));

    await waitFor(() => {
      expect(searchOf(view.router).get('country')).toBe('DE');
    });
    expect(
      await screen.findByRole('button', { name: 'Remove filter: Country is Germany' }),
    ).toBeInTheDocument();
  });

  it('shows the picked property as filtered, so the menu no longer lists it', async () => {
    const view = renderDashboard('/sites/1', {
      breakdown: forProperty('browser', [{ value: 'Chrome', count: 500 }]),
    });

    const sub = await openProperty(view, 'Browser');
    pick(await within(sub).findByRole('menuitem', { name: 'Chrome' }));
    await screen.findByRole('button', { name: 'Remove filter: Browser is Chrome' });

    const menu = await openMenu(view);

    expect(propertyNames(menu)).not.toContain('Browser');
    expect(propertyNames(menu)).toHaveLength(FILTER_PARAMS.length - 1);
  });

  it("disables a value holding ';' and never writes it to the URL", async () => {
    const view = renderDashboard('/sites/1', {
      breakdown: forProperty('source', [
        { value: 'a;b', count: 40 },
        { value: 'Google', count: 30 },
      ]),
    });

    const sub = await openProperty(view, 'Source');
    const semicolon = await within(sub).findByRole('menuitem', { name: 'a;b' });
    expect(semicolon).toHaveAttribute('aria-disabled', 'true');
    expect(await within(sub).findByRole('menuitem', { name: 'Google' })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
    pick(semicolon);

    expect(searchOf(view.router).has('source')).toBe(false);
    expect(screen.queryByRole('button', { name: /^Remove filter/ })).not.toBeInTheDocument();
  });

  it('shows a visitor value as text, never as HTML', async () => {
    const hostile = '<img src=x onerror=alert(1)>';
    const view = renderDashboard('/sites/1', {
      breakdown: forProperty('source', [{ value: hostile, count: 3 }]),
    });

    const sub = await openProperty(view, 'Source');

    expect(await within(sub).findByRole('menuitem', { name: hostile })).toBeInTheDocument();
    expect(sub.querySelector('img')).toBeNull();
  });

  it('shows "Loading…" until the values arrive', async () => {
    let release: (items: BreakdownItem[]) => void = () => undefined;
    const held = new Promise<BreakdownItem[]>((resolve) => {
      release = resolve;
    });
    const view = renderDashboard('/sites/1', { breakdown: menuValues(() => held) });

    const sub = await openProperty(view, 'Source');

    expect(await within(sub).findByRole('menuitem', { name: 'Loading…' })).toBeInTheDocument();
    release([{ value: 'Google', count: 430 }]);
    expect(await within(sub).findByRole('menuitem', { name: 'Google' })).toBeInTheDocument();
    expect(within(sub).queryByRole('menuitem', { name: 'Loading…' })).not.toBeInTheDocument();
  });

  it('shows "No values" for a property with none', async () => {
    const view = renderDashboard('/sites/1', { breakdown: menuValues([]) });

    const sub = await openProperty(view, 'UTM campaign');

    expect(await within(sub).findByRole('menuitem', { name: 'No values' })).toBeInTheDocument();
  });

  it('shows "Couldn\'t load values" when the request fails', async () => {
    const view = renderDashboard('/sites/1', { breakdown: menuValues(() => internalError()) });

    const sub = await openProperty(view, 'Source');

    expect(
      await within(sub).findByRole('menuitem', { name: "Couldn't load values" }),
    ).toBeInTheDocument();
    expect(within(sub).queryByRole('menuitem', { name: 'Loading…' })).not.toBeInTheDocument();
  });

  it('has no Add filter button once all eleven properties are filtered', async () => {
    renderDashboard(
      '/sites/1?source=Google&utm_source=news&utm_medium=email&utm_campaign=launch' +
        '&page=%2F&entry_page=%2Fpricing&exit_page=%2Fblog&country=DE&device=Desktop' +
        '&browser=Chrome&os=macOS',
    );

    expect(await screen.findAllByRole('button', { name: /^Remove filter/ })).toHaveLength(11);
    expect(screen.queryByRole('button', { name: 'Add filter' })).not.toBeInTheDocument();
  });

  it('brings the button back, listing the one property left, when a chip is removed', async () => {
    const view = renderDashboard(
      '/sites/1?source=Google&utm_source=news&utm_medium=email&utm_campaign=launch' +
        '&page=%2F&entry_page=%2Fpricing&exit_page=%2Fblog&country=DE&device=Desktop' +
        '&browser=Chrome&os=macOS',
    );
    await view.user.click(
      await screen.findByRole('button', { name: 'Remove filter: OS is macOS' }),
    );

    const menu = await openMenu(view);

    expect(propertyNames(menu)).toEqual(['OS']);
  });

  it("moves the focus to the new chip's × when the last property is picked and the button goes", async () => {
    const view = renderDashboard(
      '/sites/1?source=Google&utm_source=news&utm_medium=email&utm_campaign=launch' +
        '&page=%2F&entry_page=%2Fpricing&exit_page=%2Fblog&country=DE&device=Desktop' +
        '&browser=Chrome',
      { breakdown: forProperty('os', [{ value: 'macOS', count: 120 }]) },
    );

    const sub = await openProperty(view, 'OS');
    pick(await within(sub).findByRole('menuitem', { name: 'macOS' }));

    const remove = await screen.findByRole('button', { name: 'Remove filter: OS is macOS' });
    expect(screen.queryByRole('button', { name: 'Add filter' })).not.toBeInTheDocument();
    await waitFor(() => {
      expect(remove).toHaveFocus();
    });
  });

  it('leaves the focus alone when the page opens with all eleven properties filtered', async () => {
    renderDashboard(
      '/sites/1?source=Google&utm_source=news&utm_medium=email&utm_campaign=launch' +
        '&page=%2F&entry_page=%2Fpricing&exit_page=%2Fblog&country=DE&device=Desktop' +
        '&browser=Chrome&os=macOS',
    );

    expect(await screen.findAllByRole('button', { name: /^Remove filter/ })).toHaveLength(11);
    await cardsLoaded();
    expect(document.body).toHaveFocus();
  });
});
