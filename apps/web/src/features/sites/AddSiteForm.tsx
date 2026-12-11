import { zodResolver } from '@hookform/resolvers/zod'
import { useId, useState } from 'react'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
// zod/mini: the tree-shakable API (conventions.md section 4)
import * as z from 'zod/mini'

import { isApiError } from '@/api/errors'
import { FormField } from '@/components/FormField'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { showApiError } from '@/features/auth/formErrors'

import { type Site, useCreateSite } from './queries'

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
})
type Values = z.infer<typeof schema>
const FIELDS = ['domain', 'timezone'] as const
// The service's refusals of a domain: shown under Domain with the API's own message
const DOMAIN_CODES = new Set(['invalid_domain', 'conflict'])

/**
 * Every IANA zone the browser knows, plus UTC, and the browser's own zone to start with. Only a
 * preselection: the stats are computed on the server, in the site's timezone.
 */
function timezones(): { zones: string[]; browserZone: string } {
  const browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  const zones = new Set(Intl.supportedValuesOf('timeZone'))
  zones.add('UTC')
  zones.add(browserZone)
  return { zones: [...zones].sort(), browserZone }
}

/** A new site: its domain and timezone. `onCreated` gets the site the API answered. */
export function AddSiteForm({ onCreated }: { onCreated: (site: Site) => void }) {
  const createSite = useCreateSite()
  const [{ zones, browserZone }] = useState(timezones)
  const timezoneId = useId()
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { domain: '', timezone: browserZone },
  })
  const { errors, isSubmitting } = form.formState

  const onSubmit = form.handleSubmit(async (values) => {
    let site: Site
    try {
      site = await createSite.mutateAsync(values)
    } catch (error) {
      if (isApiError(error) && DOMAIN_CODES.has(error.code)) {
        form.setError('domain', { type: 'server', message: error.message })
      } else {
        showApiError(error, form.setError, FIELDS)
      }
      return
    }
    toast.success('Site added')
    onCreated(site)
  })

  return (
    <form noValidate onSubmit={(event) => void onSubmit(event)} className="flex flex-col gap-4">
      {errors.root?.server && (
        <Alert variant="destructive">
          <AlertDescription>{errors.root.server.message}</AlertDescription>
        </Alert>
      )}
      <FormField
        label="Domain"
        placeholder="example.com"
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        error={errors.domain?.message}
        {...form.register('domain')}
      />
      <div className="flex flex-col gap-2">
        <Label htmlFor={timezoneId}>Timezone</Label>
        <select
          id={timezoneId}
          aria-describedby={`${timezoneId}-hint`}
          className="h-9 w-full min-w-0 rounded-md border border-input bg-transparent px-2.5 py-1 text-base shadow-xs outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm dark:bg-input/30"
          {...form.register('timezone')}
        >
          {zones.map((zone) => (
            <option key={zone} value={zone}>
              {zone}
            </option>
          ))}
        </select>
        <p id={`${timezoneId}-hint`} className="text-sm text-muted-foreground">
          Days and hours in the stats follow it.
        </p>
      </div>
      <div>
        <Button type="submit" disabled={isSubmitting}>
          Add site
        </Button>
      </div>
    </form>
  )
}
