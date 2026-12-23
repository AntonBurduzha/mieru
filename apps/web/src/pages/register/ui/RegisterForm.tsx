import { zodResolver } from '@hookform/resolvers/zod';
import { Link } from '@tanstack/react-router';
import { useForm } from 'react-hook-form';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { showApiError } from '@/shared/lib/formErrors';
import { Button } from '@/shared/ui/button';
import { FormField, FormRootError } from '@/shared/ui/FormField';

import { useRegister } from '../api/useRegister';

// The API checks the rest; the length is checked here too, so the most usual mistake shows
// before a request
const schema = z.object({
  email: z.string().check(z.trim(), z.minLength(1, 'Enter your email')),
  password: z
    .string()
    .check(
      z.minLength(10, 'Password must have at least 10 characters'),
      z.maxLength(1024, 'Password must have at most 1,024 characters'),
    ),
});
type Values = z.infer<typeof schema>;
const FIELDS = ['email', 'password'] as const;
const PASSWORD_REASONS = { too_short: 'password', too_common: 'password' } as const;

export function RegisterForm() {
  const register = useRegister();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await register.mutateAsync(values);
    } catch (error) {
      showApiError(error, form.setError, FIELDS, PASSWORD_REASONS);
    }
  });

  // The same answer for a new and a known email, so nobody can learn who has an account
  if (register.isSuccess) {
    return (
      <div role="status" className="flex flex-col gap-2 text-center">
        <h2 className="text-lg font-medium">Check your inbox</h2>
        <p className="text-muted-foreground">
          We sent a link to{' '}
          <span className="break-all text-foreground">{register.variables.email}</span>. Open it to
          confirm your email, then log in.
        </p>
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
      <FormField
        label="Password"
        type="password"
        autoComplete="new-password"
        error={errors.password?.message ?? undefined}
        {...form.register('password')}
      />
      <Button type="submit" size="lg" disabled={isSubmitting} className="mt-1 w-full">
        Sign up
      </Button>
      <p className="mt-1 text-center text-[13px] text-muted-foreground">
        Already have an account?{' '}
        <Link to="/login" className="font-medium text-primary-text underline underline-offset-3">
          Log in
        </Link>
      </p>
    </form>
  );
}
