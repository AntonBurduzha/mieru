import { useMutation } from '@tanstack/react-query';

import { api, type components, data } from '@/shared/api';

type ForgotPasswordRequest = components['schemas']['ForgotPasswordRequest'];

export function useForgotPassword() {
  return useMutation({
    mutationFn: (body: ForgotPasswordRequest) =>
      data(api.POST('/api/v1/auth/forgot-password', { body })),
  });
}
