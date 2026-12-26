import { zodResolver } from '@hookform/resolvers/zod';
import { Link, useNavigate } from '@tanstack/react-router';
import { useForm } from 'react-hook-form';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { isApiError } from '@/shared/api';
import { showApiError } from '@/shared/lib/formErrors';
import { newPasswordSchema, PASSWORD_REASONS } from '@/shared/lib/newPassword';
import { Alert, AlertDescription } from '@/shared/ui/alert';
import { Button } from '@/shared/ui/button';
import { FormField, FormRootError } from '@/shared/ui/FormField';

import { useResetPassword } from '../api/useResetPassword';

const schema = z.object({ password: newPasswordSchema });
type Values = z.infer<typeof schema>;
const FIELDS = ['password'] as const;

const newLink = (
  <Link
    to="/forgot-password"
    className="font-medium text-primary-text underline underline-offset-3"
  >
    Ask for a new link
  </Link>
);

// The token is posted only on "Save the password": mail scanners open links, so a request on
// load could use it up. Then to the login page, since the reset ends every session
export function ResetPasswordForm({ token }: { token: string | undefined }) {
  const reset = useResetPassword();
  const navigate = useNavigate();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { password: '' },
  });
  const { errors, isSubmitting } = form.formState;

  if (token === undefined) {
    return (
      <p className="text-center text-muted-foreground">
        This link is incomplete. Open the link from the email again, or {newLink}.
      </p>
    );
  }

  const onSubmit = form.handleSubmit(async ({ password }) => {
    try {
      await reset.mutateAsync({ token, password });
      await navigate({ to: '/login', search: { reset: 1 } });
    } catch (error) {
      if (isApiError(error) && error.code === 'invalid_token') return;
      // The limit is hourly, so not the usual "Try again in a minute"
      if (isApiError(error) && error.status === 429) {
        form.setError('root.server', { message: 'Too many attempts, try again later' });
      } else {
        showApiError(error, form.setError, FIELDS, PASSWORD_REASONS);
      }
    }
  });

  // A used, expired or superseded link stays dead, so the form gives way to a new one
  if (isApiError(reset.error) && reset.error.code === 'invalid_token') {
    return (
      <Alert variant="destructive">
        <AlertDescription>This link is invalid or has expired. {newLink}.</AlertDescription>
      </Alert>
    );
  }

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      <FormRootError message={errors.root?.server?.message} />
      <FormField
        label="New password"
        type="password"
        autoComplete="new-password"
        error={errors.password?.message}
        {...form.register('password')}
      />
      <Button type="submit" size="lg" disabled={isSubmitting} className="mt-1 w-full">
        Save the password
      </Button>
    </form>
  );
}
