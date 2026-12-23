import { createFileRoute, useRouter } from '@tanstack/react-router';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { AuthLayout } from '@/app/layout/AuthLayout';
import { LoginForm, safeRedirect } from '@/pages/login';

const search = z.object({
  redirect: z.catch(z.optional(z.string()), undefined),
  verified: z.catch(z.optional(z.literal(1)), undefined),
});

export const Route = createFileRoute('/login')({
  validateSearch: search,
  component: LoginPage,
});

function LoginPage() {
  const { redirect, verified } = Route.useSearch();
  const router = useRouter();
  return (
    <AuthLayout title="Log in">
      <LoginForm
        verified={verified === 1}
        onLoggedIn={() => void router.navigate({ href: safeRedirect(redirect) })}
      />
    </AuthLayout>
  );
}
