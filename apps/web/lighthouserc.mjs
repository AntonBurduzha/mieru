import { readFileSync } from 'node:fs';
import path from 'node:path';
import process from 'node:process';

const BASE = 'http://localhost:3000';
const LHCI_DIR = path.join(import.meta.dirname, '.lighthouseci');

function pages() {
  if (process.env.LIGHTHOUSE_PAGES !== 'app') {
    return { url: [`${BASE}/login`, `${BASE}/register`], extraHeaders: undefined };
  }
  const stand = JSON.parse(readFileSync(path.join(LHCI_DIR, 'stand.json'), 'utf8'));
  return {
    url: [`${BASE}/sites`, `${BASE}/sites/new`, `${BASE}/sites/${String(stand.siteId)}`],
    extraHeaders: JSON.stringify({ Cookie: stand.cookie }),
  };
}

const { url, extraHeaders } = pages();

export default {
  ci: {
    collect: {
      url,
      numberOfRuns: 3,
      // Playwright's servers have exited by now; on localhost Faro stays off
      startServerCommand: 'pnpm preview',
      startServerReadyPattern: 'Local',
      startServerReadyTimeout: 30_000,
      settings: { preset: 'desktop', ...(extraHeaders ? { extraHeaders } : {}) },
    },
    assert: {
      aggregationMethod: 'median',
      assertions: {
        'largest-contentful-paint': ['error', { maxNumericValue: 2000 }],
        'cumulative-layout-shift': ['error', { maxNumericValue: 0.05 }],
        // The lab's stand-in for INP, which needs a real user's input
        'total-blocking-time': ['error', { maxNumericValue: 200 }],
      },
    },
    upload: {
      target: 'filesystem',
      outputDir: path.join(LHCI_DIR, 'report'),
    },
  },
};
