import { useMutation, useQueryClient } from '@tanstack/react-query';

import { siteQuery, sitesQuery } from '@/entities/site';
import { api, type components, data } from '@/shared/api';

type SiteCreate = components['schemas']['SiteCreate'];

export function useCreateSite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: SiteCreate) => data(api.POST('/api/v1/sites', { body })),
    onSuccess: (site) => {
      // Invalidating ['sites'] marks ['sites', id] too, so the answer is set after it
      void queryClient.invalidateQueries({ queryKey: sitesQuery.queryKey });
      queryClient.setQueryData(siteQuery(site.id).queryKey, site);
      // The "/" redirect and the /sites loader read the list with staleTime 'static', which
      // ignores the invalidation; the list is oldest first, so the new site goes last
      queryClient.setQueryData(sitesQuery.queryKey, (old) => old && [...old, site]);
    },
  });
}
