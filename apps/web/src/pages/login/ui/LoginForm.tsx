import { zodResolver } from '@hookform/resolvers/zod';
import { Link } from '@tanstack/react-router';
import { useForm } from 'react-hook-form';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import { isApiError } from '@/shared/api';
import { showApiError } from '@/shared/lib/formErrors';
import { Alert, AlertDescription } from '@/shared/ui/alert';
import { Button } from '@/shared/ui/button';
import { FormField, FormRootError } from '@/shared/ui/FormField';

import { useLogin } from '../api/useLogin';

// Only "is it filled in": the API decides the rest, with one answer for every wrong login
const schema = z.object({
  email: z.string().check(z.trim(), z.minLength(1, 'Enter your email')),
  password: z.string().check(z.minLength(1, 'Enter your password')),
});
type Values = z.infer<typeof schema>;
const FIELDS = ['email', 'password'] as const;

const NOTICES = {
  verified: 'Your email is verified. Sign in to continue.',
  reset: 'Your password is changed. Sign in with the new one.',
} as const;

export function LoginForm({
  notice,
  onLoggedIn,
}: {
  notice?: keyof typeof NOTICES | undefined;
  onLoggedIn: () => void;
}) {
  const login = useLogin();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await login.mutateAsync(values);
      onLoggedIn();
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        form.setError('root.server', { message: 'Invalid email or password' });
      } else {
        showApiError(error, form.setError, FIELDS);
      }
    }
  });

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      {notice !== undefined && (
        <Alert role="status">
          <AlertDescription>{NOTICES[notice]}</AlertDescription>
        </Alert>
      )}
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
        autoComplete="current-password"
        error={errors.password?.message}
        {...form.register('password')}
      />
      <Button type="submit" size="lg" disabled={isSubmitting} className="mt-1 w-full">
        Sign in
      </Button>
      {/* Under the button, so Tab from the password reaches "Sign in" first */}
      <p className="text-center text-[13px]">
        <Link
          to="/forgot-password"
          className="font-medium text-primary-text underline underline-offset-3"
        >
          Forgot password?
        </Link>
      </p>
      <p className="mt-1 text-center text-[13px] text-muted-foreground">
        No account?{' '}
        <Link to="/register" className="font-medium text-primary-text underline underline-offset-3">
          Create one
        </Link>
      </p>
      <p className="mt-3 text-center text-xs text-balance text-muted-foreground">
        Signing in uses a first-party session cookie. Visitors to your sites get none.
      </p>
    </form>
  );
}
