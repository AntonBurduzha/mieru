import { useMutation, useQueryClient } from '@tanstack/react-query';

import { api, type components, data } from '@/shared/api';

type ResetPasswordRequest = components['schemas']['ResetPasswordRequest'];

// Every session of the account ends, so the cache goes too
export function useResetPassword() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: ResetPasswordRequest) =>
      data(api.POST('/api/v1/auth/reset-password', { body })),
    onSuccess: () => {
      queryClient.clear();
    },
  });
}
