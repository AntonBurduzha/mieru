import { createFileRoute } from '@tanstack/react-router'

import { AuthLayout } from '@/components/AuthLayout'
import { RegisterForm } from '@/features/auth'

export const Route = createFileRoute('/register')({
  component: () => (
    <AuthLayout title="Sign up">
      <RegisterForm />
    </AuthLayout>
  ),
})
