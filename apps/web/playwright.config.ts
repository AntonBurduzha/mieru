import { defineConfig, devices } from '@playwright/test';

import { RESEND_STUB_URL } from './e2e/resend-stub';

const CI = Boolean(process.env.CI);
const LIGHTHOUSE = process.env.LIGHTHOUSE === '1';

const api = {
  command: 'uv run --directory ../backend uvicorn --factory mieru.api.app:create_app --port 8000',
  url: 'http://localhost:8000/health',
  reuseExistingServer: !CI,
  // ENV and the database URLs come from the repo's .env locally, from the job in CI
  env: { SESSION_COOKIE_SECURE: 'false' },
  timeout: 60_000,
};

// Resend's API for the journeys: it keeps each email in memory, where e2e/outbox.ts reads it
const resendStub = {
  command: 'node e2e/resend-stub.ts',
  url: `${RESEND_STUB_URL}/emails`,
  reuseExistingServer: !CI,
  timeout: 10_000,
};

// The api only queues emails; the worker delivers them to the stub with a dummy key. Variables
// win over the repo's env file, so a real RESEND_API_KEY there never sends from a journey.
// No port to poll, so it counts as started at its startup line, logged to stderr; SIGTERM lets
// a delivery in progress commit
const worker = {
  command: 'uv run --directory ../backend python -m mieru.worker',
  env: { RESEND_API_KEY: 're_stub', RESEND_BASE_URL: RESEND_STUB_URL },
  wait: { stderr: /startup_complete/ },
  gracefulShutdown: { signal: 'SIGTERM' as const, timeout: 5000 },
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
// The stub and the worker start there too: the setup's sign-up reads its verify link from the stub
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
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    ...(LIGHTHOUSE
      ? [
          {
            name: 'lighthouse-setup',
            testMatch: /lighthouse\.setup\.ts$/,
            use: { ...devices['Desktop Chrome'] },
          },
        ]
      : []),
  ],
  webServer: LIGHTHOUSE ? [resendStub, worker, preview] : [resendStub, api, worker, preview],
});
