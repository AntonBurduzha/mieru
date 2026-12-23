import {
  type Faro,
  getWebInstrumentations,
  initializeFaro,
  type TransportItem,
} from '@grafana/faro-web-sdk';
import type { AnyRouter } from '@tanstack/react-router';

export type FaroApi = Pick<Faro['api'], 'pushError' | 'pushEvent' | 'setView'>;

// Faro's recommended list: browser quirks and extensions' scripts, not the app's errors,
// which would otherwise feed the "Web exceptions" alert
const BROWSER_NOISE = [
  /^ResizeObserver loop limit exceeded$/,
  /^ResizeObserver loop completed with undelivered notifications$/,
  /^Script error\.$/,
  /chrome-extension:\/\//,
  /moz-extension:\/\//,
];

export function initFaro(router: AnyRouter, collectorUrl: string): FaroApi {
  const faro = initializeFaro({
    url: collectorUrl,
    app: { name: 'mieru-web', version: buildVersion(), environment: window.location.hostname },
    instrumentations: getWebInstrumentations({ captureConsole: false }),
    sessionTracking: { persistent: false },
    trackGeolocation: false,
    ignoreErrors: BROWSER_NOISE,
    beforeSend: scrub,
  });
  trackViews(router, faro.api);
  return faro.api;
}

// From index.html, not import.meta.env: a literal would change this chunk's hash and every
// chunk that names it. `%VITE_GIT_SHA%` left as it is means no commit was given
function buildVersion(): string {
  const sha = document.querySelector('meta[name="mieru-version"]')?.getAttribute('content') ?? '';
  return sha === '' || sha.startsWith('%') ? 'dev' : sha;
}

// The view is the route pattern (/sites/$siteId), never the real path with its ids
function trackViews(router: AnyRouter, api: FaroApi): void {
  let current: string | null = null;
  const update = () => {
    const name = viewName(router);
    if (name === null || name === current) return;
    current = name;
    api.setView({ name });
  };
  update();
  router.subscribe('onResolved', update);
}

function viewName(router: AnyRouter): string | null {
  const leaf: { fullPath?: unknown } | undefined = router.state.matches.at(-1);
  if (typeof leaf?.fullPath !== 'string') return null;
  // TanStack ends an index route's path with a slash: /sites/$siteId/
  return leaf.fullPath.length > 1 ? leaf.fullPath.replace(/\/$/, '') : leaf.fullPath;
}

const URL_QUERY = /(https?:\/\/[^\s?#"'<>]*)\?[^\s"'<>]*/g;
const PATH_QUERY = /^(\/[^\s?#]*)\?\S*$/;
// /api/v1/sites/42/stats, /sites/42
const SITE_ID = /(\/api\/v1)?\/sites\/\d+(?![\w-])/g;

// Privacy: no query strings (filters, campaign tags), no site ids, no raw user agent
function scrub(item: TransportItem): TransportItem {
  const scrubbed = scrubValue(item) as TransportItem;
  // A missing meta must not throw inside Faro's transport
  const meta = (scrubbed as { meta?: TransportItem['meta'] }).meta;
  if (meta?.browser !== undefined) {
    const browser = { ...meta.browser };
    delete browser.userAgent;
    scrubbed.meta = { ...meta, browser };
  }
  return scrubbed;
}

function scrubValue(value: unknown): unknown {
  if (typeof value === 'string') {
    return value
      .replace(URL_QUERY, '$1')
      .replace(PATH_QUERY, '$1')
      .replace(SITE_ID, (_match, api: string | undefined) =>
        api === undefined ? '/sites/$siteId' : '/api/v1/sites/{site_id}',
      );
  }
  if (Array.isArray(value)) return value.map(scrubValue);
  if (value !== null && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value).map(([key, inner]) => [key, scrubValue(inner)]),
    );
  }
  return value;
}
