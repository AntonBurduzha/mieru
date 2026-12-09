import { zodResolver } from '@hookform/resolvers/zod'
import { Link } from '@tanstack/react-router'
import { useForm } from 'react-hook-form'
// zod/mini: the tree-shakable API, so the login page stays within its size budget
import * as z from 'zod/mini'

import { FormField } from '@/components/FormField'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { showApiError } from './formErrors'
import { useRegister } from './queries'

// The API checks the email's form and a common password; the length is checked here too, so
// the most usual mistake shows before a request (conventions.md section 7.3)
const schema = z.object({
  email: z.string().check(z.trim(), z.minLength(1, 'Enter your email')),
  password: z
    .string()
    .check(
      z.minLength(10, 'Password must have at least 10 characters'),
      z.maxLength(1024, 'Password must have at most 1,024 characters'),
    ),
})
type Values = z.infer<typeof schema>
const FIELDS = ['email', 'password'] as const
const PASSWORD_REASONS = { too_short: 'password', too_common: 'password' } as const

export function RegisterForm() {
  const register = useRegister()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  })
  const { errors, isSubmitting } = form.formState

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await register.mutateAsync(values)
    } catch (error) {
      showApiError(error, form.setError, FIELDS, PASSWORD_REASONS)
    }
  })

  // The same answer for a new and a known email, so nobody can learn who has an account
  if (register.isSuccess) {
    return (
      <div role="status" className="flex flex-col gap-2">
        <h2 className="text-lg font-medium">Check your inbox</h2>
        <p className="text-muted-foreground">
          We sent a link to{' '}
          <span className="break-all text-foreground">{register.variables.email}</span>. Open it to
          confirm your email, then log in.
        </p>
      </div>
    )
  }

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      {errors.root?.server && (
        <Alert variant="destructive">
          <AlertDescription>{errors.root.server.message}</AlertDescription>
        </Alert>
      )}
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
      <Button type="submit" disabled={isSubmitting}>
        Sign up
      </Button>
      <p className="text-sm text-muted-foreground">
        Already have an account?{' '}
        <Link to="/login" className="text-foreground underline underline-offset-4">
          Log in
        </Link>
      </p>
    </form>
  )
}
