# Decisions: tracker

> The tracking script. Part of the [decision index](../decisions.md); the design itself is in [tracker.md](../tracker.md).

| # | Decision | Chosen | Main alternative | Why |
|---|---|---|---|---|
| 42 | Tracker tests | Playwright in Chromium only, against the built `dist/p.js` | Vitest with jsdom for the logic, plus one Playwright page test | jsdom fakes exactly what the script depends on: `document.currentScript`, `fetch` with `keepalive`, `navigator.webdriver`, `file:` pages and history events. In a real browser the whole suite still runs in about 2 s. Cost: CI downloads Chromium's headless shell on every run |
| 44 | Serving the tracker | `ingest` reads `p.js` once at startup and serves it, and a gzipped copy, from memory | Caddy's `encode gzip` on the ingest site; a CDN | The response is decided in the app, so pytest proves the headers and the compression, and it is the same behind Caddy and in a local run. No request compresses anything. A missing file costs `/js/p.js` and never event collection. Cost: a new script reaches a running ingest only on its next start, which every deploy does anyway |
| 45 | Where the tracker is built | A Node stage in the backend Dockerfile runs `build.mjs` and copies `dist/p.js` into the package | CI's `tracker` job hands `dist/p.js` to the image job as an artifact; committing the built file | One commit gives one image with everything it serves, a local `docker build` gives the same image as CI, and the size budget fails the image build too. Cost: Node and the tracker's dev dependencies in the build (not in the runtime image), and a slower build without cache |
