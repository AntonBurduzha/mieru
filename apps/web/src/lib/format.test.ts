import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  countryName,
  flagEmoji,
  formatBucket,
  formatDuration,
  formatPercent,
  todayIn,
} from './format'

// The browser's zone is UTC+14 here, the furthest from UTC, so a label moved into the
// browser's zone, or a date read in it, lands on another hour or day. vi.hoisted runs before
// the imports above, so format.ts is first loaded in that zone; Node applies a TZ set at
// runtime. The app's types have no Node, hence the cast to reach process.env
const zone = vi.hoisted(() => {
  const { env } = (
    globalThis as unknown as { process: { env: Record<string, string | undefined> } }
  ).process
  const original = env.TZ
  env.TZ = 'Pacific/Kiritimati'
  return { env, original }
})

afterAll(() => {
  if (zone.original === undefined) delete zone.env.TZ
  else zone.env.TZ = zone.original
})

describe('the browser zone of these tests', () => {
  it('is Pacific/Kiritimati', () => {
    expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe('Pacific/Kiritimati')
    expect(new Date('2026-11-01T00:00:00Z').getHours()).toBe(14)
  })
})

describe('formatPercent', () => {
  it('shows an integer percent with a percent sign', () => {
    expect(formatPercent(41)).toBe('41%')
  })

  it('shows 0 and 100', () => {
    expect(formatPercent(0)).toBe('0%')
    expect(formatPercent(100)).toBe('100%')
  })
})

describe('formatDuration', () => {
  it.each([
    [0, '0s'],
    [45, '45s'],
    [151, '2m 31s'],
    [3720, '1h 2m'],
  ])('shows %i seconds as %s', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text)
  })
})

describe('formatBucket', () => {
  it.each([
    ['2026-11-01', '1', 'Nov', ['31', 'Oct']],
    ['2026-12-31', '31', 'Dec', ['30', 'Jan']],
  ])('labels the day %s by its own day and month', (date, day, month, wrong) => {
    const label = formatBucket(date)

    expect(label).toMatch(new RegExp(`\\b${day}\\b`))
    expect(label).toContain(month)
    for (const text of wrong) expect(label).not.toMatch(new RegExp(`\\b${text}\\b`))
  })

  it.each([
    ['2026-10-25T03:00:00+03:00', '03:00'],
    // The second 03:00 of the night the clocks go back
    ['2026-10-25T03:00:00+02:00', '03:00'],
    ['2026-11-01T23:00:00-05:00', '23:00'],
    ['2026-11-01T00:00:00+00:00', '00:00'],
  ])("labels the hour %s by its local start, never the browser's zone: %s", (date, label) => {
    expect(formatBucket(date)).toBe(label)
  })
})

describe('countryName', () => {
  it('names a country in the browser locale', () => {
    expect(countryName('DE')).toBe('Germany')
    expect(countryName('UA')).toBe('Ukraine')
  })

  it('calls ZZ "Unknown"', () => {
    expect(countryName('ZZ')).toBe('Unknown')
  })
})

describe('flagEmoji', () => {
  // A flag is a pair of regional-indicator symbols, U+1F1E6 for A on to U+1F1FF for Z
  it.each([
    ['NL', '\u{1F1F3}\u{1F1F1}'],
    ['DE', '\u{1F1E9}\u{1F1EA}'],
    ['UA', '\u{1F1FA}\u{1F1E6}'],
    ['US', '\u{1F1FA}\u{1F1F8}'],
    ['AZ', '\u{1F1E6}\u{1F1FF}'],
  ])('shows %s as its pair of regional indicators', (code, flag) => {
    expect(flagEmoji(code)).toBe(flag)
  })

  it('shows no flag for ZZ, an unknown country', () => {
    expect(flagEmoji('ZZ')).toBe('')
  })

  it.each(['', 'N', 'NLD', 'nl', 'Nl', 'N1', '12', ' NL', 'NL ', 'É', 'ÉU', '@['])(
    'shows no flag for %j, not two letters A-Z',
    (code) => {
      expect(flagEmoji(code)).toBe('')
    },
  )
})

describe('todayIn', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it.each([
    // 20:00 UTC is already the next day in Kiritimati, and still the same day in UTC
    ['2026-11-15T20:00:00Z', 'UTC', '2026-11-15'],
    ['2026-11-15T20:00:00Z', 'Pacific/Kiritimati', '2026-11-16'],
    ['2026-11-15T20:00:00Z', 'Europe/Kyiv', '2026-11-15'],
    // 03:00 UTC is still the day before in Los Angeles, while the browser is on the 16th
    ['2026-11-16T03:00:00Z', 'America/Los_Angeles', '2026-11-15'],
    ['2026-11-16T03:00:00Z', 'Europe/Kyiv', '2026-11-16'],
    // New Year in Kyiv two hours before UTC
    ['2026-12-31T22:30:00Z', 'Europe/Kyiv', '2027-01-01'],
  ])('at %s, today in %s is %s', (now, timezone, today) => {
    vi.setSystemTime(new Date(now))

    expect(todayIn(timezone)).toBe(today)
  })
})
