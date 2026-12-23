import { mkdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

import { expect, test as setup } from '@playwright/test';

import { standUp } from './stand';

// lighthouserc.mjs reads stand.json from here
const LHCI_DIR = fileURLToPath(new URL('../.lighthouseci/', import.meta.url));

interface LighthouseStand {
  siteId: number;
  cookie: string;
}

setup('a seeded site for Lighthouse', async ({ page }) => {
  setup.setTimeout(120_000);
  const { siteId } = await standUp(page, 'lighthouse');

  const cookies = await page.context().cookies();
  expect(cookies.map((cookie) => cookie.name)).toContain('mieru_session');
  const stand: LighthouseStand = {
    siteId,
    cookie: cookies.map((cookie) => `${cookie.name}=${cookie.value}`).join('; '),
  };

  await mkdir(LHCI_DIR, { recursive: true });
  await writeFile(`${LHCI_DIR}stand.json`, `${JSON.stringify(stand, null, 2)}\n`);
});
