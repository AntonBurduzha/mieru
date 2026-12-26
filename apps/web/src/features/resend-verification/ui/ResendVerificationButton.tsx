import { isApiError } from '@/shared/api';
import { formMessage } from '@/shared/lib/formErrors';
import { Button } from '@/shared/ui/button';

import { useResendVerification } from '../api/useResendVerification';

// Registration and resending share one limit of 3 emails an hour to an address
function failureMessage(error: unknown): string {
  if (isApiError(error) && error.status === 429) return 'Too many emails, try again later';
  return formMessage(error);
}

// Once sent, the button gives way to the answer, so it can't send twice; a failure keeps it
export function ResendVerificationButton() {
  const resend = useResendVerification();
  if (resend.isSuccess) return <span className="font-medium">Sent. Check your inbox.</span>;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2">
      <Button
        variant="link"
        size="xs"
        className="h-auto px-0 text-sm"
        disabled={resend.isPending}
        onClick={() => {
          resend.mutate();
        }}
      >
        Resend the email
      </Button>
      {resend.isError && <span>{failureMessage(resend.error)}</span>}
    </span>
  );
}
