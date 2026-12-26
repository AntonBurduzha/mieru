import { createFileRoute } from '@tanstack/react-router';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { AuthLayout } from '@/app/layout/AuthLayout';
import { ResetPasswordForm } from '@/pages/reset-password';

const search = z.object({
  token: z.catch(z.optional(z.string().check(z.minLength(1))), undefined),
});

export const Route = createFileRoute('/reset-password')({
  validateSearch: search,
  component: ResetPasswordPage,
});

function ResetPasswordPage() {
  const { token } = Route.useSearch();
  return (
    <AuthLayout title="Choose a new password">
      <ResetPasswordForm token={token} />
    </AuthLayout>
  );
}
