import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { findCard, lastQuery, renderDashboard, searchOf } from '@/test/dashboard';
import { reading } from '@/test/text';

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
