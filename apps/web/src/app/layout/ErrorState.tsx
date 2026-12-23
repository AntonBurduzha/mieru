import { useEffect } from 'react';

import { isApiError } from '@/shared/api';
import { useDocumentTitle } from '@/shared/lib/useDocumentTitle';
import { Button } from '@/shared/ui/button';

export function ErrorState({ error }: { error: unknown }) {
  useDocumentTitle('Something went wrong');
  const requestId = isApiError(error) ? error.requestId : null;
  const offline = isApiError(error) && error.code === 'network_error';
  useEffect(() => {
    console.error('route_error', { requestId, error });
  }, [requestId, error]);
  return (
    <main className="mx-auto flex max-w-md flex-col items-start gap-4 px-4 py-16">
      <h1 className="text-2xl font-semibold" tabIndex={-1}>
        {offline ? "Can't reach Mieru" : 'Something went wrong'}
      </h1>
      <p className="text-muted-foreground">
        {offline
          ? 'Check your connection, then reload the page.'
          : 'Reload the page to try again. If it keeps happening, quote the request id below.'}
      </p>
      {requestId !== null && (
        <p className="text-sm">
          Request id: <code className="font-mono">{requestId}</code>
        </p>
      )}
      <Button
        onClick={() => {
          window.location.reload();
        }}
      >
        Reload
      </Button>
    </main>
  );
}
