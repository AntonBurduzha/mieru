import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@tanstack/react-router';
// Here, not in queries.ts: that one is in the entry chunk, and only the lazy pages need sonner
import { toast } from 'sonner';

import { api } from '@/shared/api';
import { formMessage } from '@/shared/lib/formErrors';

// Nothing of the user stays cached; a failure says so, since the session is still open
export function useLogout() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: async () => {
      await api.POST('/api/v1/auth/logout');
    },
    onSuccess: async () => {
      queryClient.clear();
      await navigate({ to: '/login' });
    },
    onError: (error) => {
      toast.error(`Couldn't log out. ${formMessage(error)}`);
    },
  });
}
