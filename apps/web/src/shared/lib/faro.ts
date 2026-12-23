import type { AnyRouter } from '@tanstack/react-router';

import type { FaroApi } from './faro-start';

// terraform output faro_collector_url, public in every browser; empty keeps Faro off
export const FARO_COLLECTOR_URL =
  'https://faro-collector-prod-eu-west-8.aws-eu-west-3-0.grafana.net/collect/a92b11e99090dade53dfc8247e211813';

const SWITCH = 'mieru_faro';

let faroApi: FaroApi | null = null;
let starting: Promise<void> | null = null;
const reported = new WeakSet<Error>();

export function shouldStart(
  location: { protocol: string; hostname: string },
  storage: Pick<Storage, 'getItem'>,
): boolean {
  if (readSwitch(storage) === 'on') return true;
  return location.protocol === 'https:' && location.hostname !== 'localhost';
}

export function startFaro(
  router: AnyRouter,
  collectorUrl: string = FARO_COLLECTOR_URL,
): Promise<void> {
  if (starting !== null) return starting;
  if (collectorUrl === '' || !shouldStart(window.location, safeStorage)) return Promise.resolve();
  starting = start(router, collectorUrl);
  return starting;
}

async function start(router: AnyRouter, collectorUrl: string): Promise<void> {
  watchLeaving();
  try {
    const { initFaro } = await loadStart();
    faroApi = initFaro(router, collectorUrl);
  } catch {
    faroApi = null;
  }
}

// beforeunload fires as the navigation starts; pagehide covers a closed mobile tab and the
// back-forward cache, and pageshow its return
let leaving = false;

function watchLeaving(): void {
  const leave = () => {
    leaving = true;
  };
  window.addEventListener('beforeunload', leave);
  window.addEventListener('pagehide', leave);
  window.addEventListener('pageshow', () => {
    leaving = false;
  });
}

let sdkLoading = false;

// While set, the root route's vite:preloadError reload leaves the event alone, so a failed SDK
// load lands in start's catch (Safari's error names no chunk). A flag, not a listener of our
// own: Chrome runs listeners in the order added, so ours would run after the root route's
export function isLoadingFaro(): boolean {
  return sdkLoading;
}

// A dynamic import, so none of the SDK is first-load JS
async function loadStart() {
  sdkLoading = true;
  try {
    return await import('./faro-start');
  } finally {
    sdkLoading = false;
  }
}

export function reportError(error: unknown): void {
  if (faroApi === null) return;
  const value = error instanceof Error ? error : new Error(String(error));
  // An error boundary renders, and runs its effect, more than once for the same error
  if (reported.has(value)) return;
  reported.add(value);
  try {
    faroApi.pushError(value);
  } catch {
    // Faro failing never reaches the app
  }
}

export function reportApiError({ route, status }: { route: string; status: number | 'network' }) {
  if (faroApi === null) return;
  // A reload or a page left aborts the fetches in flight: the browser, not the api
  if (status === 'network' && leaving) return;
  try {
    faroApi.pushEvent('api_error', { route, status: String(status) });
  } catch {
    // Faro failing never reaches the app
  }
}

function readSwitch(storage: Pick<Storage, 'getItem'>): string | null {
  try {
    return storage.getItem(SWITCH);
  } catch {
    return null;
  }
}

// localStorage itself throws where the browser blocks storage
const safeStorage: Pick<Storage, 'getItem'> = {
  getItem: (key) => {
    try {
      return window.localStorage.getItem(key);
    } catch {
      return null;
    }
  },
};
