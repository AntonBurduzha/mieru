import { useMutation, useQueryClient } from '@tanstack/react-query';

import { meQuery } from '@/entities/session';
import { api, type components, data } from '@/shared/api';

type Credentials = components['schemas']['LoginRequest'];

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Credentials) => data(api.POST('/api/v1/auth/login', { body })),
    onSuccess: (me) => {
      queryClient.setQueryData(meQuery.queryKey, me);
    },
  });
}
