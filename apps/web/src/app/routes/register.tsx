import { createFileRoute } from '@tanstack/react-router';

import { AuthLayout } from '@/app/layout/AuthLayout';
import { RegisterForm } from '@/pages/register';

export const Route = createFileRoute('/register')({
  component: () => (
    <AuthLayout title="Sign up">
      <RegisterForm />
    </AuthLayout>
  ),
});
