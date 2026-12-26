import { useMutation } from '@tanstack/react-query';

import { api } from '@/shared/api';

// The API queues the link and the worker sends it; nothing cached changes until it's opened
export function useResendVerification() {
  return useMutation({
    mutationFn: async () => {
      await api.POST('/api/v1/auth/resend-verification');
    },
  });
}
