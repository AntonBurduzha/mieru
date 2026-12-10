import type { UseQueryResult } from '@tanstack/react-query'
import { renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ApiError } from '@/api/errors'

import { problemOf, useStatsProblem } from './useStatsProblem'

const BUSY = new ApiError({ status: 503, code: 'stats_unavailable', message: 'Stats are busy' })
const BROKEN = new ApiError({ status: 500, code: 'internal_error', message: 'Internal error' })

/** The parts of a query result problemOf reads. */
function result(state: Partial<UseQueryResult>): UseQueryResult {
  return {
    data: undefined,
    error: null,
    failureReason: null,
    isError: false,
    isPlaceholderData: false,
    isFetching: false,
    errorUpdatedAt: 0,
    ...state,
  } as UseQueryResult
}

describe('problemOf', () => {
  it("is busy while the retries of stats_unavailable run over the previous view's numbers", () => {
    expect(problemOf(result({ data: 845, isPlaceholderData: true, failureReason: BUSY }))).toBe(
      'busy',
    )
  })

  it("is nothing while the view's own numbers are on screen", () => {
    expect(problemOf(result({ data: 845, failureReason: BUSY }))).toBeNull()
  })

  it('is nothing on first load, and while another failure is still being retried', () => {
    expect(problemOf(result({}))).toBeNull()
    expect(problemOf(result({ data: 845, isPlaceholderData: true, failureReason: BROKEN }))).toBe(
      null,
    )
  })

  it('is the error once a failure is final', () => {
    expect(problemOf(result({ error: BROKEN, isError: true }))).toBe('error')
    expect(problemOf(result({ error: BUSY, isError: true }))).toBe('busy')
  })
})

describe('useStatsProblem', () => {
  const failedBusy = result({ error: BUSY, isError: true, errorUpdatedAt: 1000 })

  function renderProblem() {
    return renderHook((query: UseQueryResult) => useStatsProblem(query), {
      initialProps: failedBusy,
    })
  }

  it("stays busy while the next round asks, over the previous view's numbers", () => {
    const { result: problem, rerender } = renderProblem()
    expect(problem.current).toBe('busy')

    // The round's request clears the error; the failure's time stays
    rerender(result({ data: 845, isPlaceholderData: true, isFetching: true, errorUpdatedAt: 1000 }))

    expect(problem.current).toBe('busy')
  })

  it("never lends the hold to another view's first load", () => {
    const { result: problem, rerender } = renderProblem()

    rerender(result({ data: 845, isPlaceholderData: true, isFetching: true, errorUpdatedAt: 0 }))

    expect(problem.current).toBeNull()
  })

  it('lets go once the numbers arrive', () => {
    const { result: problem, rerender } = renderProblem()

    rerender(result({ data: 845, errorUpdatedAt: 1000 }))

    expect(problem.current).toBeNull()
  })
})
