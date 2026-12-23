import { zodResolver } from '@hookform/resolvers/zod';
import { ChevronDownIcon } from 'lucide-react';
import { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
// zod/mini, not zod: the full one would push the page over its size budget
import * as z from 'zod/mini';

import type { Site } from '@/entities/site';
import { isApiError } from '@/shared/api';
import { showApiError } from '@/shared/lib/formErrors';
import { Button } from '@/shared/ui/button';
import { FormField, FormRootError } from '@/shared/ui/FormField';
import { Label } from '@/shared/ui/label';

import { useCreateSite } from '../api/useCreateSite';

// The domain's rules live on the server (clean_domain); only the obvious mistakes show here
const schema = z.object({
  domain: z
    .string()
    .check(
      z.trim(),
      z.minLength(1, 'Enter a domain'),
      z.maxLength(253, 'A domain has at most 253 characters'),
    ),
  timezone: z.string(),
});
type Values = z.infer<typeof schema>;
const FIELDS = ['domain', 'timezone'] as const;
const DOMAIN_CODES = new Set(['invalid_domain', 'conflict']);

// Only a preselection: the stats are computed on the server, in the site's timezone
function timezones(): { zones: string[]; browserZone: string } {
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const zones = new Set(Intl.supportedValuesOf('timeZone'));
  zones.add('UTC');
  zones.add(browserZone);
  return { zones: [...zones].sort(), browserZone };
}

export function AddSiteForm({ onCreated }: { onCreated: (site: Site) => void }) {
  const createSite = useCreateSite();
  const [{ zones, browserZone }] = useState(timezones);
  const timezoneId = useId();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { domain: '', timezone: browserZone },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    let site: Site;
    try {
      site = await createSite.mutateAsync(values);
    } catch (error) {
      if (isApiError(error) && DOMAIN_CODES.has(error.code)) {
        form.setError('domain', { type: 'server', message: error.message });
      } else {
        showApiError(error, form.setError, FIELDS);
      }
      return;
    }
    toast.success('Site added');
    onCreated(site);
  });

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4.5">
      <FormRootError message={errors.root?.server?.message} />
      <FormField
        label="Domain"
        hint="Without https:// or www."
        placeholder="example.com"
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        error={errors.domain?.message}
        {...form.register('domain')}
      />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={timezoneId}>Timezone</Label>
        {/* Drawn like the text field, with its own chevron in place of the browser's arrow */}
        <div className="relative">
          <select
            id={timezoneId}
            aria-describedby={`${timezoneId}-hint`}
            className="h-9.5 w-full min-w-0 appearance-none rounded-md border border-input bg-card pr-9 pl-3 text-base focus-visible:border-transparent focus-visible:-outline-offset-1 md:text-sm"
            {...form.register('timezone')}
          >
            {zones.map((zone) => (
              <option key={zone} value={zone}>
                {zone}
              </option>
            ))}
          </select>
          <ChevronDownIcon
            aria-hidden
            className="pointer-events-none absolute top-2.75 right-3 size-4 text-muted-foreground"
          />
        </div>
        <p id={`${timezoneId}-hint`} className="text-[12.5px] text-muted-foreground">
          Days in your reports start at midnight here.
        </p>
      </div>
      <Button type="submit" size="lg" disabled={isSubmitting} className="mt-1 w-full">
        Add site
      </Button>
    </form>
  );
}
