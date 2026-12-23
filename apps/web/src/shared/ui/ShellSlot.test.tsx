import { render, screen, within } from '@testing-library/react';
import { userEvent } from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { renderInShell } from '@/test/shell';

import { ShellSlot, ShellSlotsProvider, ShellSlotTarget, useShellSlotFilled } from './ShellSlot';

describe('a shell slot inside the app shell', () => {
  it('portals header-start into the header, not into the page body', async () => {
    const main = await renderInShell(
      <ShellSlot name="header-start">
        <span>start content</span>
      </ShellSlot>,
    );

    expect(within(screen.getByRole('banner')).getByText('start content')).toBeInTheDocument();
    expect(within(main).queryByText('start content')).not.toBeInTheDocument();
  });

  it('portals header-end into the header, not into the page body', async () => {
    const main = await renderInShell(
      <ShellSlot name="header-end">
        <span>end content</span>
      </ShellSlot>,
    );

    expect(within(screen.getByRole('banner')).getByText('end content')).toBeInTheDocument();
    expect(within(main).queryByText('end content')).not.toBeInTheDocument();
  });

  it('portals footer-end into the footer, not into the page body', async () => {
    const main = await renderInShell(
      <ShellSlot name="footer-end">
        <span>footer content</span>
      </ShellSlot>,
    );

    expect(within(screen.getByRole('contentinfo')).getByText('footer content')).toBeInTheDocument();
    expect(within(main).queryByText('footer content')).not.toBeInTheDocument();
  });

  it('keeps each slot in its own target', async () => {
    await renderInShell(
      <>
        <ShellSlot name="header-start">
          <span>one</span>
        </ShellSlot>
        <ShellSlot name="footer-end">
          <span>two</span>
        </ShellSlot>
      </>,
    );

    expect(within(screen.getByRole('banner')).queryByText('two')).not.toBeInTheDocument();
    expect(within(screen.getByRole('contentinfo')).queryByText('one')).not.toBeInTheDocument();
  });

  it('puts the start content before the end content in the header', async () => {
    await renderInShell(
      <>
        <ShellSlot name="header-end">
          <span>the end</span>
        </ShellSlot>
        <ShellSlot name="header-start">
          <span>the start</span>
        </ShellSlot>
      </>,
    );

    const header = screen.getByRole('banner');
    const start = within(header).getByText('the start');
    const end = within(header).getByText('the end');
    expect(start.compareDocumentPosition(end) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('takes its content out of the target when the slot unmounts', async () => {
    function Page() {
      const [shown, setShown] = useState(true);
      return (
        <>
          <button
            type="button"
            onClick={() => {
              setShown(false);
            }}
          >
            hide
          </button>
          {shown && (
            <ShellSlot name="header-start">
              <span>start content</span>
            </ShellSlot>
          )}
        </>
      );
    }
    await renderInShell(<Page />);
    expect(within(screen.getByRole('banner')).getByText('start content')).toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole('button', { name: 'hide' }));

    expect(screen.queryByText('start content')).not.toBeInTheDocument();
  });
});

describe('useShellSlotFilled', () => {
  function Filled() {
    return <output>{useShellSlotFilled('header-start') ? 'filled' : 'empty'}</output>;
  }

  it('says whether a page has put content into the slot, until that slot unmounts', async () => {
    function Page() {
      const [shown, setShown] = useState(true);
      return (
        <>
          <button
            type="button"
            onClick={() => {
              setShown(false);
            }}
          >
            hide
          </button>
          {shown && (
            <ShellSlot name="header-start">
              <span>start content</span>
            </ShellSlot>
          )}
          <ShellSlot name="footer-end">
            <span>footer content</span>
          </ShellSlot>
        </>
      );
    }
    render(
      <ShellSlotsProvider>
        <ShellSlotTarget name="header-start" />
        <Filled />
        <Page />
      </ShellSlotsProvider>,
    );
    expect(screen.getByRole('status')).toHaveTextContent('filled');

    await userEvent.setup().click(screen.getByRole('button', { name: 'hide' }));

    expect(screen.getByRole('status')).toHaveTextContent('empty');
  });

  it('is false with no provider', () => {
    render(<Filled />);

    expect(screen.getByRole('status')).toHaveTextContent('empty');
  });
});

describe('a shell slot with no provider', () => {
  it('renders its children where it stands', () => {
    render(
      <div data-testid="here">
        <ShellSlot name="header-start">
          <span>in place</span>
        </ShellSlot>
      </div>,
    );

    expect(within(screen.getByTestId('here')).getByText('in place')).toBeInTheDocument();
  });
});
