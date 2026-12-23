import { defineConfig, devices } from '@playwright/test';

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

const preview = {
  // CI has just built the app in an earlier step
  command: CI ? 'pnpm preview' : 'pnpm build && pnpm preview',
  url: 'http://localhost:3000/login',
  reuseExistingServer: !CI || LIGHTHOUSE,
  timeout: 120_000,
};

// The journeys run against the real api (Postgres and Redis from `docker compose up -d`)
// and the built app on :3000, whose proxy sends /api to :8000 as Caddy does in production.
// Under `pnpm lighthouse` the api must already run: lhci measures after Playwright's servers exit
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
  webServer: LIGHTHOUSE ? [preview] : [api, preview],
});
