import { useMutation, useQueryClient } from '@tanstack/react-query';

import { api, data } from '@/shared/api';

// Every older session ends, so the cache goes too
export function useVerifyEmail() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => data(api.POST('/api/v1/auth/verify-email', { body: { token } })),
    onSuccess: () => {
      queryClient.clear();
    },
  });
}
