import fsd from '@feature-sliced/steiger-plugin';
import { defineConfig } from 'steiger';

export default defineConfig([
  ...fsd.configs.recommended,
  // Vitest helpers, outside the layers
  { ignores: ['./src/test/**'] },
  {
    // A few tests mount the whole app through app/router, from whatever layer they test
    files: ['./src/**/*.test.{ts,tsx}'],
    rules: { 'fsd/forbidden-imports': 'off' },
  },
]);
