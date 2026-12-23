// The size budgets of frontend.md "Quality bar", read from the last `vite build`.
// For a route: the gzipped JS a first load of it downloads, which is the entry chunk, the
// lazy chunks of the route and of its layouts, and every chunk they import statically.
// Prints one line per budget and exits 1 when one is over.
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { gzipSync } from 'node:zlib';

const DIST = new URL('../dist/', import.meta.url).pathname;
const KB = 1024;

const budgets = [
  { name: 'JS, /login', routes: ['src/app/routes/login.tsx'], limit: 150 * KB },
  {
    name: 'JS, /sites/$siteId',
    routes: ['src/app/routes/_app.tsx', 'src/app/routes/_app/sites/$siteId/index.tsx'],
    limit: 250 * KB,
  },
];
const CSS_LIMIT = 30 * KB;

/** @type {Record<string, {file: string, isEntry?: boolean, imports?: string[]}>} */
const manifest = JSON.parse(readFileSync(join(DIST, '.vite/manifest.json'), 'utf8'));

const gzipped = (file) => gzipSync(readFileSync(join(DIST, file)), { level: 9 }).length;

/** The chunk keys a first load needs: the given ones and their static imports, recursively. */
function closure(keys) {
  const seen = new Set();
  const visit = (key) => {
    if (seen.has(key)) return;
    const chunk = manifest[key];
    if (chunk === undefined) throw new Error(`size: ${key} is not in the manifest`);
    seen.add(key);
    for (const imported of chunk.imports ?? []) visit(imported);
  };
  keys.forEach(visit);
  return seen;
}

const entries = Object.keys(manifest).filter((key) => manifest[key].isEntry);

/** The router plugin splits a route file into chunks keyed `<file>?tsr-split=...`. */
function routeChunks(route) {
  const keys = Object.keys(manifest).filter((key) => key === route || key.startsWith(`${route}?`));
  if (keys.length === 0) throw new Error(`size: no chunk for ${route}; was it renamed?`);
  return keys;
}

const kb = (bytes) => `${(bytes / KB).toFixed(1)} KB`;
let over = false;
const report = (name, bytes, limit) => {
  const ok = bytes <= limit;
  over ||= !ok;
  console.log(`${ok ? 'ok  ' : 'OVER'} ${name}: ${kb(bytes)} gzipped (budget ${kb(limit)})`);
};

for (const { name, routes, limit } of budgets) {
  const keys = closure([...entries, ...routes.flatMap(routeChunks)]);
  const bytes = [...keys].reduce((sum, key) => sum + gzipped(manifest[key].file), 0);
  report(name, bytes, limit);
}

const css = readdirSync(join(DIST, 'assets')).filter((file) => file.endsWith('.css'));
report(
  'CSS',
  css.reduce((sum, file) => sum + gzipped(join('assets', file)), 0),
  CSS_LIMIT,
);

process.exit(over ? 1 : 0);
