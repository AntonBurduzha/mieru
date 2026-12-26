import { zodResolver } from '@hookform/resolvers/zod';
import { Link } from '@tanstack/react-router';
import { useForm } from 'react-hook-form';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { isApiError } from '@/shared/api';
import { showApiError } from '@/shared/lib/formErrors';
import { Button } from '@/shared/ui/button';
import { FormField, FormRootError } from '@/shared/ui/FormField';

import { useForgotPassword } from '../api/useForgotPassword';

const schema = z.object({
  email: z.string().check(z.trim(), z.minLength(1, 'Enter your email')),
});
type Values = z.infer<typeof schema>;
const FIELDS = ['email'] as const;

export function ForgotPasswordForm() {
  const forgot = useForgotPassword();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '' },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await forgot.mutateAsync(values);
    } catch (error) {
      // The limit is hourly, so not the usual "Try again in a minute"
      if (isApiError(error) && error.status === 429) {
        form.setError('root.server', { message: 'Too many attempts, try again later' });
      } else {
        showApiError(error, form.setError, FIELDS);
      }
    }
  });

  const backToLogin = (
    <p className="mt-1 text-center text-[13px] text-muted-foreground">
      <Link to="/login" className="font-medium text-primary-text underline underline-offset-3">
        Back to login
      </Link>
    </p>
  );

  // The same answer for a known and an unknown email, so nobody can learn who has an account
  if (forgot.isSuccess) {
    return (
      <div role="status" className="flex flex-col gap-2 text-center">
        <h2 className="text-lg font-medium">Check your inbox</h2>
        <p className="text-muted-foreground">
          If <span className="break-all text-foreground">{forgot.variables.email}</span> has an
          account, we sent it a link. It works for 1 hour.
        </p>
        {backToLogin}
      </div>
    );
  }

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      <FormRootError message={errors.root?.server?.message} />
      <FormField
        label="Email"
        type="email"
        autoComplete="email"
        error={errors.email?.message}
        {...form.register('email')}
      />
      <Button type="submit" size="lg" disabled={isSubmitting} className="mt-1 w-full">
        Send the link
      </Button>
      {backToLogin}
    </form>
  );
}
