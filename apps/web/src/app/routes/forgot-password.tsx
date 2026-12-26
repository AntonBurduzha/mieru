import { createFileRoute } from '@tanstack/react-router';

import { AuthLayout } from '@/app/layout/AuthLayout';
import { ForgotPasswordForm } from '@/pages/forgot-password';

export const Route = createFileRoute('/forgot-password')({
  component: () => (
    <AuthLayout title="Reset your password">
      <ForgotPasswordForm />
    </AuthLayout>
  ),
});
