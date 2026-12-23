import { createFileRoute } from '@tanstack/react-router';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { AuthLayout } from '@/app/layout/AuthLayout';
import { VerifyEmail } from '@/pages/verify-email';

const search = z.object({
  token: z.catch(z.optional(z.string().check(z.minLength(1))), undefined),
});

export const Route = createFileRoute('/verify-email')({
  validateSearch: search,
  component: VerifyEmailPage,
});

function VerifyEmailPage() {
  const { token } = Route.useSearch();
  return (
    <AuthLayout title="Confirm your email">
      <VerifyEmail token={token} />
    </AuthLayout>
  );
}
