// readCsp(caddyfile) against the real ops/caddy/Caddyfile, the CSP's one source, and against
// small inline Caddyfiles for the cases the real one doesn't have: no header on the dashboard, a
// CSP on another site block. Runs in the project's default environment (jsdom, for the shared
// setup file); node:fs works the same under it.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

import { readCsp } from './caddy-csp.mjs';

const CADDYFILE = readFileSync(join(import.meta.dirname, '../../../ops/caddy/Caddyfile'), 'utf8');

const DASHBOARD_CSP = "default-src 'self'; script-src 'self'; frame-ancestors 'none'";
const INGEST_CSP = "default-src 'none'; img-src https://ingest.example";

/** A Caddyfile shaped like the real one: snippets, the dashboard, ingest and the catch-alls. */
function caddyfile({ dashboard = '', ingest = '' } = {}) {
  return `{
	email {$ACME_EMAIL}
}

(security_headers) {
	header {
		X-Content-Type-Options "nosniff"
		-Server
	}
}

{$MIERU_DOMAIN} {
	import security_headers
${dashboard}
	handle {
		root * /srv/web/current
		try_files {path} /index.html
		file_server
	}
}

in.{$MIERU_DOMAIN} {
	import security_headers
	header Access-Control-Allow-Origin "*"
${ingest}
	reverse_proxy ingest-1:8001 ingest-2:8001
}

https:// {
	abort
}
`;
}

describe('readCsp', () => {
  it("returns the real Caddyfile's dashboard CSP, whole and without its quotes", () => {
    const csp = readCsp(CADDYFILE);

    // The exact value of the dashboard's header line: nothing cut off, nothing added
    expect(CADDYFILE).toContain(`header Content-Security-Policy "${csp}"`);
    expect(csp.startsWith("default-src 'self';")).toBe(true);
    expect(csp).not.toMatch(/["\n]/);
    for (const directive of [
      "script-src 'self'",
      "font-src 'self'",
      "object-src 'none'",
      "frame-ancestors 'none'",
    ]) {
      expect(csp.split('; '), directive).toContain(directive);
    }
  });

  it("returns the dashboard site block's CSP from an inline Caddyfile", () => {
    const csp = readCsp(
      caddyfile({ dashboard: `\theader Content-Security-Policy "${DASHBOARD_CSP}"` }),
    );

    expect(csp).toBe(DASHBOARD_CSP);
  });

  it("never picks up the ingest site block's CSP", () => {
    const csp = readCsp(
      caddyfile({
        dashboard: `\theader Content-Security-Policy "${DASHBOARD_CSP}"`,
        ingest: `\theader Content-Security-Policy "${INGEST_CSP}"`,
      }),
    );

    expect(csp).toBe(DASHBOARD_CSP);
  });

  it('throws when the dashboard site block has no CSP header', () => {
    expect(() => readCsp(caddyfile())).toThrow();
  });

  it('throws when only the ingest site block has a CSP header', () => {
    expect(() =>
      readCsp(caddyfile({ ingest: `\theader Content-Security-Policy "${INGEST_CSP}"` })),
    ).toThrow();
  });

  it('throws on an empty Caddyfile', () => {
    expect(() => readCsp('')).toThrow();
  });
});
