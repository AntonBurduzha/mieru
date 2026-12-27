// Reads the dashboard's Content-Security-Policy from ops/caddy/Caddyfile, its one source, so
// `vite preview` (vite.config.ts) and the CSP journey (e2e/csp.spec.ts) use production's value.
// The Caddyfile is `caddy fmt` shaped: a site block opens and closes at column 0, tab-indented inside.

const DASHBOARD = '{$MIERU_DOMAIN} {';
const CSP_LINE = /^\s*header Content-Security-Policy "([^"]+)"\s*$/;

/**
 * The value of the `header Content-Security-Policy "..."` line in the dashboard site block.
 * @param {string} caddyfile the Caddyfile's text
 * @returns {string} the CSP, without its quotes
 * @throws {Error} when the dashboard site block has no CSP header
 */
export function readCsp(caddyfile) {
  const lines = caddyfile.split('\n');
  const start = lines.indexOf(DASHBOARD);
  if (start !== -1) {
    for (const line of lines.slice(start + 1)) {
      if (line === '}') break;
      const match = CSP_LINE.exec(line);
      if (match?.[1]) return match[1];
    }
  }
  throw new Error(`Caddyfile: no Content-Security-Policy header in the ${DASHBOARD} site block`);
}
