import { type ComponentProps, useId } from 'react'

import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

/**
 * A labelled input with its error under it. The error is the input's accessible description
 * and marks it invalid, so a screen reader reads it with the field.
 */
export function FormField({
  label,
  error,
  ...input
}: ComponentProps<typeof Input> & { label: string; error?: string | undefined }) {
  const id = useId()
  const errorId = `${id}-error`
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        aria-invalid={error !== undefined}
        aria-describedby={error !== undefined ? errorId : undefined}
        {...input}
      />
      {error !== undefined && (
        <p id={errorId} className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
