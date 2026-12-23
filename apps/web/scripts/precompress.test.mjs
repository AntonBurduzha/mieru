// precompress(dir) against a small dist/ in a temporary folder: a .gz beside every text file
// Caddy serves precompressed, the same bytes once decompressed, and nothing else touched.
// Runs in the project's default environment: the shared setup file (src/test/setup.ts) needs
// jsdom's window, and node:fs and node:zlib work the same under it.
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { gunzipSync } from 'node:zlib';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { precompress } from './precompress.mjs';

/** The text files Caddy serves with their .gz copy, as `vite build` lays them out. */
const TEXT_FILES = {
  'index.html': '<!doctype html><html><body><div id="root"></div></body></html>\n',
  'favicon.svg': '<svg xmlns="http://www.w3.org/2000/svg"><circle r="8"/></svg>\n',
  'theme-init.js': 'document.documentElement.classList.add("dark")\n'.repeat(20),
  'assets/index-Bl9eM9tA.js': 'export const answer = 42\n'.repeat(200),
  'assets/index-CTf6ZxKl.css': 'body { margin: 0 }\n'.repeat(100),
  'assets/nested/login-C_wUArJ4.js': 'export default function Login() {}\n'.repeat(50),
};

/** Files that get no .gz: other types, and everything under .vite/, even text. */
const OTHER_FILES = {
  'stats.json': '{"pages": 1}\n',
  'robots.txt': 'User-agent: *\n',
  'assets/logo.png': Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2, 3]),
  'assets/inter-latin.woff2': Buffer.from([0x77, 0x4f, 0x46, 0x32, 9, 8, 7, 6]),
  '.vite/manifest.json': '{"index.html": {"file": "assets/index-Bl9eM9tA.js"}}\n',
  '.vite/deps/chunk.js': 'export const dep = 1\n',
  '.vite/report.html': '<p>report</p>\n',
};

let dist;

async function writeTree(root, files) {
  for (const [path, content] of Object.entries(files)) {
    await mkdir(dirname(join(root, path)), { recursive: true });
    await writeFile(join(root, path), content);
  }
}

/** Every file under root, as sorted paths relative to it. */
async function listFiles(root) {
  const entries = await readdir(root, { recursive: true, withFileTypes: true });
  return entries
    .filter((entry) => entry.isFile())
    .map((entry) => join(entry.parentPath, entry.name).slice(root.length + 1))
    .sort();
}

beforeEach(async () => {
  dist = await mkdtemp(join(tmpdir(), 'mieru-precompress-'));
  await writeTree(dist, { ...TEXT_FILES, ...OTHER_FILES });
});

afterEach(async () => {
  await rm(dist, { recursive: true, force: true });
});

describe('precompress', () => {
  it('writes a .gz beside every html, js, css and svg file, nested ones too', async () => {
    await precompress(dist);

    for (const path of Object.keys(TEXT_FILES)) {
      expect(existsSync(join(dist, `${path}.gz`)), `${path}.gz`).toBe(true);
    }
  });

  it('writes .gz files that decompress to the same bytes as their file', async () => {
    await precompress(dist);

    for (const path of Object.keys(TEXT_FILES)) {
      const original = await readFile(join(dist, path));
      const compressed = await readFile(join(dist, `${path}.gz`));
      expect(gunzipSync(compressed).equals(original), path).toBe(true);
    }
  });

  it('leaves the original files as they were', async () => {
    await precompress(dist);

    for (const [path, content] of Object.entries({ ...TEXT_FILES, ...OTHER_FILES })) {
      expect((await readFile(join(dist, path))).equals(Buffer.from(content)), path).toBe(true);
    }
  });

  it('compresses nothing under .vite/', async () => {
    await precompress(dist);

    const viteFiles = (await listFiles(dist)).filter((path) => path.startsWith('.vite/'));
    expect(viteFiles).toEqual(['.vite/deps/chunk.js', '.vite/manifest.json', '.vite/report.html']);
  });

  it('gives json, txt, png and woff2 files no .gz', async () => {
    await precompress(dist);

    for (const path of [
      'stats.json',
      'robots.txt',
      'assets/logo.png',
      'assets/inter-latin.woff2',
    ]) {
      expect(existsSync(join(dist, `${path}.gz`)), `${path}.gz`).toBe(false);
    }
  });

  it('adds exactly one .gz per text file and nothing else', async () => {
    await precompress(dist);

    const expected = [
      ...Object.keys(TEXT_FILES),
      ...Object.keys(TEXT_FILES).map((path) => `${path}.gz`),
      ...Object.keys(OTHER_FILES),
    ].sort();
    expect(await listFiles(dist)).toEqual(expected);
  });

  it('never compresses a .gz again when it runs twice', async () => {
    await precompress(dist);
    const afterFirst = await listFiles(dist);

    await precompress(dist);

    const afterSecond = await listFiles(dist);
    expect(afterSecond).toEqual(afterFirst);
    expect(afterSecond.filter((path) => path.endsWith('.gz.gz'))).toEqual([]);
    const html = await readFile(join(dist, 'index.html'));
    expect(gunzipSync(await readFile(join(dist, 'index.html.gz'))).equals(html)).toBe(true);
  });
});
