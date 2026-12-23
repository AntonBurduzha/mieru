// Writes a gzip copy beside every text file of the build, which Caddy serves as is
// (`file_server { precompressed gzip }`, frontend.md "Rendering and deploy"). Level 9: each file is
// compressed once, at build time, so the slowest level costs nothing at request time.
// dist/.vite/ holds the manifest for scripts/size.mjs and is never served.
import { readdir, readFile, writeFile } from 'node:fs/promises';
import { join, relative, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { promisify } from 'node:util';
import { gzip } from 'node:zlib';

const TEXT = /\.(html|js|css|svg)$/;
const gzipAsync = promisify(gzip);

/**
 * Writes `<file>.gz` beside every .html, .js, .css and .svg file under `dir`, outside `.vite/`.
 * @param {string} dir
 * @returns {Promise<string[]>} the files compressed, relative to `dir`
 */
export async function precompress(dir) {
  const entries = await readdir(dir, { recursive: true, withFileTypes: true });
  const files = entries
    .filter((e) => e.isFile() && TEXT.test(e.name))
    .map((e) => relative(dir, join(e.parentPath, e.name)))
    .filter((file) => file.split(sep)[0] !== '.vite');
  await Promise.all(
    files.map(async (file) => {
      const path = join(dir, file);
      await writeFile(`${path}.gz`, await gzipAsync(await readFile(path), { level: 9 }));
    }),
  );
  return files.sort();
}

// Run as a script (`pnpm build:dist`), not when the test imports it
if (import.meta.url === pathToFileURL(process.argv[1] ?? '').href) {
  const dist = new URL('../dist', import.meta.url).pathname;
  const files = await precompress(dist);
  console.log(`precompress: ${files.length} files gzipped in dist/`);
}
