// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { act, waitFor } from '@testing-library/react'

import { queryKeys } from '@/lib/query-keys'
import type { AgentRunStatus } from '@/types/agent-run'
import {
  JOB_POLL_MS,
  RUN_POLL_MS,
  useAcceptRun,
  useAgentRun,
  useAgentRunSummary,
  useCreateAgentRun,
  useSendRunFeedback,
} from '../use-agent-runs'
import { apiError, makeRun } from './helpers/agent-run-fixtures'
import { createTestQueryClient, renderHookWithClient } from './helpers/test-utils'

const mockApi = {
  get: jest.fn(),
  summary: jest.fn(),
  create: jest.fn(),
  feedback: jest.fn(),
  accept: jest.fn(),
}

jest.mock('@/lib/api', () => ({
  agentRunsApi: new Proxy(
    {},
    {
      get:
        (_target, name: keyof typeof mockApi) =>
        (...args: unknown[]) =>
          mockApi[name](...args),
    },
  ),
}))

const request = {
  parent_run_id: 'run-1',
  start_from: 'base',
  relation: 'replication',
} as const

describe('use-agent-runs hooks', () => {
  beforeEach(() => {
    jest.resetAllMocks()
  })

  it.each<[AgentRunStatus, number | false, boolean?]>([
    ['queued', RUN_POLL_MS],
    ['running', RUN_POLL_MS],
    ['waiting_job', JOB_POLL_MS],
    ['waiting_job', RUN_POLL_MS, true],
    ['needs_input', false],
    ['review', false],
    ['failed', false],
    ['interrupted', false],
    ['done', false],
    ['cancelled', false],
  ])('reads a run that is %s again after %p', async (status, interval, cancelled = false) => {
    mockApi.get.mockResolvedValue(makeRun({ status, cancel_requested: cancelled }))
    const { result, queryClient } = renderHookWithClient(() => useAgentRun('run-1'))
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    const query = queryClient.getQueryCache().getAll()[0]!
    const { refetchInterval } = query.observers[0]!.options
    expect((refetchInterval as (q: typeof query) => unknown)(query)).toBe(interval)
  })

  it('asks for the summary only when enabled', async () => {
    renderHookWithClient(() => useAgentRunSummary({ enabled: false }))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(mockApi.summary).not.toHaveBeenCalled()
  })

  it('sends the same request with the same key until it gets through', async () => {
    mockApi.create.mockRejectedValueOnce(new Error('offline'))
    mockApi.create.mockRejectedValueOnce(new Error('offline'))
    mockApi.create.mockResolvedValue(makeRun({ id: 'run-2' }))
    const { result } = renderHookWithClient(() => useCreateAgentRun())
    const send = (body: Parameters<typeof result.current.mutateAsync>[0]) =>
      act(async () => {
        await result.current.mutateAsync(body).catch(() => undefined)
      })

    await send(request)
    await send({ ...request })
    await send({ ...request, message: '変えた' })
    await send({ ...request, message: '変えた' })

    const keys = mockApi.create.mock.calls.map(([, key]) => key as string)
    expect(keys[0]).toBeTruthy()
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).not.toBe(keys[1])
    // It got through: asking for the same once more is a new run.
    expect(keys[3]).not.toBe(keys[2])
  })

  it('shows the answered run at once and refreshes the lists', async () => {
    const queryClient = createTestQueryClient()
    queryClient.setDefaultOptions({ queries: { gcTime: Infinity } })
    const detail = queryKeys.agentRuns.detail('run-1')
    const list = queryKeys.agentRuns.list({ limit: 20 })
    queryClient.setQueryData(detail, makeRun())
    queryClient.setQueryData(list, { items: [], total: 0 })
    mockApi.feedback.mockResolvedValue(makeRun({ status: 'queued' }))
    const { result } = renderHookWithClient(() => useSendRunFeedback('run-1'), {
      queryClient,
    })

    await act(async () => {
      await result.current.mutateAsync('直して')
    })

    expect(mockApi.feedback).toHaveBeenCalledWith('run-1', '直して')
    expect(queryClient.getQueryData(detail)).toMatchObject({ status: 'queued' })
    expect(queryClient.getQueryState(detail)?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(list)?.isInvalidated).toBe(true)
  })

  it.each([
    [409, true],
    [500, false],
  ])('after a %p, reading the run again is %p', async (status, reads) => {
    mockApi.feedback.mockRejectedValue(apiError(status, 'The run is running'))
    const { result, queryClient } = renderHookWithClient(() => useSendRunFeedback('run-1'))
    const spy = jest.spyOn(queryClient, 'invalidateQueries')

    await act(async () => {
      await result.current.mutateAsync('直して').catch(() => undefined)
    })

    const calls = spy.mock.calls.map(([filters]) => filters?.queryKey)
    expect(calls).toEqual(reads ? [queryKeys.agentRuns.detail('run-1')] : [])
  })

  it('refreshes the tasks after closing a run, which can complete one', async () => {
    mockApi.accept.mockResolvedValue(makeRun({ status: 'done' }))
    const { result, queryClient } = renderHookWithClient(() => useAcceptRun('run-1'))
    const spy = jest.spyOn(queryClient, 'invalidateQueries')

    await act(async () => {
      await result.current.mutateAsync({ complete_task: true })
    })

    const calls = spy.mock.calls.map(([filters]) => filters?.queryKey)
    expect(calls).toEqual(
      expect.arrayContaining([
        queryKeys.tasks.all,
        queryKeys.goals.all,
        queryKeys.dashboard.all,
      ]),
    )
  })
})
