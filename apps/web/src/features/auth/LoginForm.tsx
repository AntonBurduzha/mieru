import { zodResolver } from '@hookform/resolvers/zod'
import { Link } from '@tanstack/react-router'
import { useForm } from 'react-hook-form'
// zod/mini: the tree-shakable API, so the login page stays within its size budget
import * as z from 'zod/mini'

import { isApiError } from '@/api/errors'
import { FormField } from '@/components/FormField'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

import { formMessage, showApiError } from './formErrors'
import { useLogin } from './queries'

// Only "is it filled in": the API decides the rest, with one answer for every wrong login
const schema = z.object({
  email: z.string().check(z.trim(), z.minLength(1, 'Enter your email')),
  password: z.string().check(z.minLength(1, 'Enter your password')),
})
type Values = z.infer<typeof schema>
const FIELDS = ['email', 'password'] as const

export function LoginForm({
  verified,
  onLoggedIn,
}: {
  /** Arrived from the verify page: say the email is confirmed. */
  verified: boolean
  onLoggedIn: () => void
}) {
  const login = useLogin()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  })
  const { errors, isSubmitting } = form.formState

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      await login.mutateAsync(values)
      onLoggedIn()
    } catch (error) {
      if (isApiError(error) && error.status === 401) {
        form.setError('root.server', { message: 'Invalid email or password' })
      } else if (isApiError(error) && error.status === 422) {
        showApiError(error, form.setError, FIELDS)
      } else {
        form.setError('root.server', { message: formMessage(error) })
      }
    }
  })

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      {verified && (
        <Alert role="status">
          <AlertDescription>Your email is verified. Log in to continue.</AlertDescription>
        </Alert>
      )}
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
        autoComplete="current-password"
        error={errors.password?.message}
        {...form.register('password')}
      />
      <Button type="submit" disabled={isSubmitting}>
        Log in
      </Button>
      <p className="text-sm text-muted-foreground">
        No account yet?{' '}
        <Link to="/register" className="text-foreground underline underline-offset-4">
          Sign up
        </Link>
      </p>
    </form>
  )
}
