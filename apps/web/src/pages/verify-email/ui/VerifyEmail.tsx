import { Link, useNavigate } from '@tanstack/react-router';

import { isApiError } from '@/shared/api';
import { formMessage } from '@/shared/lib/formErrors';
import { Alert, AlertDescription } from '@/shared/ui/alert';
import { Button } from '@/shared/ui/button';

import { useVerifyEmail } from '../api/useVerifyEmail';

// Only on a click: mail scanners open links, so a request on load would verify for whoever got
// the link. Then to the login page, since verifying ends every older session
export function VerifyEmail({ token }: { token: string | undefined }) {
  const verify = useVerifyEmail();
  const navigate = useNavigate();

  if (token === undefined) {
    return (
      <p className="text-muted-foreground">
        This link is incomplete. Open the link from the email again, or{' '}
        <Link to="/register" className="text-foreground underline underline-offset-4">
          sign up
        </Link>{' '}
        to get a new one.
      </p>
    );
  }

  const confirm = () => {
    verify.mutate(token, {
      onSuccess: () => void navigate({ to: '/login', search: { verified: 1 } }),
    });
  };
  const expired = isApiError(verify.error) && verify.error.code === 'invalid_token';

  return (
    <div className="flex flex-col gap-4">
      {verify.isError && (
        <Alert variant="destructive">
          <AlertDescription>
            {expired
              ? 'This link is invalid or has expired. Sign up again to get a new one.'
              : formMessage(verify.error)}
          </AlertDescription>
        </Alert>
      )}
      <p className="text-muted-foreground">Confirm that this email address is yours.</p>
      <Button onClick={confirm} disabled={verify.isPending || verify.isSuccess || expired}>
        Confirm
      </Button>
    </div>
  );
}
