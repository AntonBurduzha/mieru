// Every number the app shows goes through Intl, in the browser's locale (frontend.md section 8)

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })
const exact = new Intl.NumberFormat(undefined)

/** 12345 as "12.3K": for tight spaces; show formatNumber's exact value in a tooltip. */
export function formatCompact(value: number): string {
  return compact.format(value)
}

/** 12345 as "12,345". */
export function formatNumber(value: number): string {
  return exact.format(value)
}
