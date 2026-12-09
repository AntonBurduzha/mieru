import { createFileRoute, useRouter } from '@tanstack/react-router'
// zod/mini: the tree-shakable API, so the login page stays within its size budget
import * as z from 'zod/mini'

import { AuthLayout } from '@/components/AuthLayout'
import { LoginForm, safeRedirect } from '@/features/auth'

const search = z.object({
  redirect: z.catch(z.optional(z.string()), undefined),
  verified: z.catch(z.optional(z.literal(1)), undefined),
})

export const Route = createFileRoute('/login')({
  validateSearch: search,
  component: LoginPage,
})

function LoginPage() {
  const { redirect, verified } = Route.useSearch()
  const router = useRouter()
  return (
    <AuthLayout title="Log in">
      <LoginForm
        verified={verified === 1}
        onLoggedIn={() => void router.navigate({ href: safeRedirect(redirect) })}
      />
    </AuthLayout>
  )
}
