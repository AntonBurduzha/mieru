# Tracking script

> Part of the [system design](README.md).

Plain JavaScript in `apps/tracker/src/p.js`, no framework or dependencies. `node build.mjs` minifies it with terser into `dist/p.js`: about 790 bytes, 500 gzipped.

## Size budget

1 KB gzipped at most. Over 1,024 bytes the build exits 1 and writes nothing; CI's `tracker` job runs it on every PR. For scale: Plausible's old script is 1.3 KB, its current one about 2.5 KB, Google Analytics over 100 KB.

Left out to keep the size: outbound links, file downloads, scroll depth, form tracking. A guide for proxying the script through the customer's own domain, against ad blockers, is a stretch item.

## The snippet

With the optional stub that queues calls made before the script loads:

```html
<script>window.mieru=window.mieru||function(){(mieru.q=mieru.q||[]).push(arguments)}</script>
<script defer data-domain="example.com" src="https://in.mieru.example/js/p.js"></script>
```

The api returns it in each site's `snippet` ([api.md](api.md)), with the site's domain and the environment's ingest host (`INGEST_BASE_URL`).

## Behaviour

- **Transport:** `fetch(url, {method: 'POST', keepalive: true, headers: {'Content-Type': 'text/plain'}})`; `keepalive` lets the request finish while the page unloads. `url` is `new URL('/api/event', script.src)`, so events always go to the host the script came from.
- **The body** always has the five keys of [api.md](api.md): `n`, `d` (`data-domain`, or `location.hostname` without it), `u` (`location.href`), `r` (`document.referrer`, or `null` when empty) and `p` (`{}`, or the props with every value through `String()`).
- **Failures** are swallowed: no error on the customer's page, no retry. The script can't usefully retry, and ingest counts its own drops.
- **Page views:** one on load, then one after `history.pushState` or on `popstate`, only when `location.pathname` changed. A new query string or hash is not a page view.
- **Custom events:** `mieru(name, {props})` sends one event. Queued calls are sent once each, in order, after the load page view.
- **Refusing:** on a `file:` page, when `navigator.webdriver` is true, or when `localStorage.mieru_ignore` is `"true"` (read once, inside `try`, since reading storage can throw; never written). A refused script still defines `window.mieru` and empties the queue, so a site's calls don't throw; it sends nothing.
- **Stores in the browser:** nothing.

## Serving it

- The backend image's `tracker` stage, a Node stage, runs the same build, so an oversized script fails the image too. One commit gives one image with everything it serves, and a local `docker build` matches CI.
- Ingest reads the file once at startup (`mieru.ingest.tracker`) and keeps it and a gzipped copy in memory. It serves `GET` and `HEAD /js/p.js` with `Cache-Control: public, max-age=86400` and `Vary: Accept-Encoding`, gzipped when `Accept-Encoding` allows. The app, not Caddy or a CDN, decides the response, so pytest proves the headers and the compression, and no request compresses anything. A new script reaches a running ingest on its next start, which every deploy does.
- Without a built file, ingest logs `tracker_missing`, answers `404` on `/js/p.js`, and still collects events.

## Tests

Playwright in Chromium against the built file (`apps/tracker/test/`). Not jsdom: it fakes exactly what the script depends on (`document.currentScript`, `fetch` with `keepalive`, `navigator.webdriver`, `file:` pages, history events), and the real browser still runs the suite in about 2 s. Every test sets `navigator.webdriver` itself, because Playwright's default is `true`. `test/server.mjs` serves the fixture pages and answers `POST /api/event` with `202`, printing each body; `pnpm --dir apps/tracker dev` runs it on port 5179 with the unminified source.
