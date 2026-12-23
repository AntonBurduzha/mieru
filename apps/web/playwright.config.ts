import { defineConfig, devices } from '@playwright/test';

const CI = Boolean(process.env.CI);
const LIGHTHOUSE = process.env.LIGHTHOUSE === '1';
// Under `pnpm test:visual`, whose scripts/visual.sh starts the pinned Playwright image as a
// browser server and passes its endpoint
const VISUAL = process.env.VISUAL === '1';
const VISUAL_WS_ENDPOINT = process.env.VISUAL_WS_ENDPOINT ?? '';
if (VISUAL && !VISUAL_WS_ENDPOINT) {
  throw new Error(
    'VISUAL_WS_ENDPOINT is not set: run the screenshot tests with `pnpm test:visual`',
  );
}

const api = {
  command: 'uv run --directory ../backend uvicorn --factory mieru.api.app:create_app --port 8000',
  url: 'http://localhost:8000/health',
  reuseExistingServer: !CI,
  // ENV and the database URLs come from the repo's .env locally, from the job in CI
  env: { SESSION_COOKIE_SECURE: 'false' },
  timeout: 60_000,
};

const preview = {
  // CI has just built the app in an earlier step
  command: CI ? 'pnpm preview' : 'pnpm build && pnpm preview',
  url: 'http://localhost:3000/login',
  reuseExistingServer: !CI || LIGHTHOUSE,
  timeout: 120_000,
};

// The journeys run against the real api (Postgres and Redis from `docker compose up -d`)
// and the built app on :3000, whose proxy sends /api to :8000 as Caddy does in production.
// Under `pnpm lighthouse` the api must already run: lhci measures after Playwright's servers exit.
// Under `pnpm test:visual` the browser runs in the pinned Linux image, so the screenshots match
// their baselines on every machine; it reaches the preview on this host's loopback through the
// connection, and every /api call is answered by the spec's fixtures, so no api runs
export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  reporter: CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://localhost:3000',
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      testIgnore: /visual\.spec\.ts$/,
      use: { ...devices['Desktop Chrome'] },
    },
    ...(LIGHTHOUSE
      ? [
          {
            name: 'lighthouse-setup',
            testMatch: /lighthouse\.setup\.ts$/,
            use: { ...devices['Desktop Chrome'] },
          },
        ]
      : []),
    ...(VISUAL
      ? [
          {
            name: 'visual',
            testMatch: /visual\.spec\.ts$/,
            // No platform in the name: the runner may be macOS, the browser is always Linux
            snapshotPathTemplate: '{testDir}/{testFilePath}-snapshots/{arg}{ext}',
            use: {
              ...devices['Desktop Chrome'],
              connectOptions: { wsEndpoint: VISUAL_WS_ENDPOINT, exposeNetwork: '<loopback>' },
            },
          },
        ]
      : []),
  ],
  // The visual run never reuses a server on :3000: `pnpm dev` there would be screenshotted
  webServer: VISUAL
    ? [{ ...preview, reuseExistingServer: false }]
    : LIGHTHOUSE
      ? [preview]
      : [api, preview],
});
