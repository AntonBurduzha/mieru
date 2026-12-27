import tailwindcss from '@tailwindcss/vite';
import { tanstackRouter } from '@tanstack/router-plugin/vite';
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

import { readCsp } from './scripts/caddy-csp.mjs';

// The api on :8000 behind the same origin, as Caddy does in production. changeOrigin stays
// off and Origin isn't rewritten, so the api's Origin check sees http://localhost:3000
const proxy = { '/api': { target: 'http://localhost:8000' } };

// Production's CSP from Caddy's config, its one source (frontend.md "Headers"), read for
// `vite preview` only: the image build has no ops/, and `pnpm dev` sends no CSP
function caddyCsp(): string {
  return readCsp(readFileSync(new URL('../../ops/caddy/Caddyfile', import.meta.url), 'utf8'));
}

export default defineConfig(({ isPreview }) => ({
  plugins: [
    // Before the React plugin: it writes src/app/routeTree.gen.ts and splits each route's code
    tanstackRouter({
      target: 'react',
      autoCodeSplitting: true,
      routesDirectory: './src/app/routes',
      generatedRouteTree: './src/app/routeTree.gen.ts',
    }),
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: { port: 3000, strictPort: true, proxy },
  preview: {
    port: 3000,
    strictPort: true,
    proxy,
    headers: isPreview ? { 'Content-Security-Policy': caddyCsp() } : {},
  },
  // dist/.vite/manifest.json: scripts/size.mjs follows each route's static imports in it
  build: { manifest: true },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'scripts/**/*.test.mjs'],
    restoreMocks: true,
  },
}));
