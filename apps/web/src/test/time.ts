import { afterEach, beforeEach, vi } from 'vitest';

/**
 * Each test of the enclosing `describe` starts at `iso`, on fake time that still moves on by
 * itself, so Testing Library's waits keep working; real time comes back after it.
 */
export function useLiveFakeTime(iso: string): void {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(iso));
  });

  afterEach(() => {
    vi.useRealTimers();
  });
}
