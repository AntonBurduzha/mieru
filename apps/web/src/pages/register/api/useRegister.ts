import { useMutation } from '@tanstack/react-query';

import { api, type components, data } from '@/shared/api';

type Credentials = components['schemas']['LoginRequest'];

export function useRegister() {
  return useMutation({
    mutationFn: (body: Credentials) => data(api.POST('/api/v1/auth/register', { body })),
  });
}
