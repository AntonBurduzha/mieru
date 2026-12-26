// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

// The API checks the rest; the length is checked here too, so the most usual mistake shows
// before a request
export const newPasswordSchema = z
  .string()
  .check(
    z.minLength(10, 'Password must have at least 10 characters'),
    z.maxLength(1024, 'Password must have at most 1,024 characters'),
  );

// The API's refusals of a new password (`details.reason`), shown under the `password` field
export const PASSWORD_REASONS = { too_short: 'password', too_common: 'password' } as const;
