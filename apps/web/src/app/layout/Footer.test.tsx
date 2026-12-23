import { render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Footer } from './Footer';

describe('the footer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('says © and the current year with the product name', () => {
    vi.setSystemTime(new Date('2031-06-15T12:00:00Z'));

    render(<Footer />);

    expect(screen.getByRole('contentinfo')).toHaveTextContent('© 2031 Mieru');
  });

  it('follows the clock into the next year', () => {
    vi.setSystemTime(new Date('2032-06-15T12:00:00Z'));

    render(<Footer />);

    const footer = screen.getByRole('contentinfo');
    expect(footer).toHaveTextContent('© 2032 Mieru');
    expect(footer).not.toHaveTextContent('2031');
  });

  it('has no links: the mark is not a link home, and no Docs or Privacy pages exist yet', () => {
    vi.setSystemTime(new Date('2031-06-15T12:00:00Z'));

    render(<Footer />);

    expect(within(screen.getByRole('contentinfo')).queryAllByRole('link')).toHaveLength(0);
  });

  it('hides the mark from assistive technology', () => {
    vi.setSystemTime(new Date('2031-06-15T12:00:00Z'));

    render(<Footer />);

    const footer = screen.getByRole('contentinfo');
    expect(within(footer).queryByRole('img')).not.toBeInTheDocument();
    expect(footer.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  });
});
