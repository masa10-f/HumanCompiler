// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * @jest-environment jsdom
 */

const mockGetSession = jest.fn()
const mockRefreshSession = jest.fn()
const mockFetchWithFallback = jest.fn()

jest.mock('../supabase', () => ({
  supabase: {
    auth: {
      getSession: () => mockGetSession(),
      refreshSession: () => mockRefreshSession(),
    },
  },
}))

jest.mock('../fetch-with-fallback', () => ({
  fetchWithFallback: (...args: unknown[]) => mockFetchWithFallback(...args),
}))

jest.mock('../config', () => ({
  getApiEndpoint: jest.fn(() => ''),
  appConfig: {
    api: {
      timeout: 30000,
      retryAttempts: 0,
      retryDelay: 0,
    },
    security: {
      enforceHttps: false,
    },
  },
  safeLog: jest.fn(),
}))

jest.mock('../errors', () => {
  const actual = jest.requireActual('../errors')
  return {
    ...actual,
    logError: jest.fn(),
  }
})

import { agentRunsApi } from '../api'

function respondWith(body: unknown, status = 200) {
  mockFetchWithFallback.mockResolvedValue({
    ok: true,
    status,
    statusText: 'OK',
    json: jest.fn().mockResolvedValue(body),
  })
}

function lastCall() {
  const [url, options] = mockFetchWithFallback.mock.calls.at(-1)!
  return { url, method: options.method, headers: options.headers, body: options.body }
}

describe('agentRunsApi', () => {
  beforeEach(() => {
    jest.clearAllMocks()
    mockGetSession.mockResolvedValue({
      data: {
        session: {
          access_token: 'test-token',
          expires_at: Math.floor(Date.now() / 1000) + 3600,
        },
      },
      error: null,
    })
    respondWith({})
  })

  it('lists with every filter, the statuses one by one', async () => {
    await agentRunsApi.list({
      status: ['review', 'failed'],
      task_id: 't1',
      limit: 20,
      offset: 0,
    })

    const url = new URL(lastCall().url, 'http://localhost')
    expect(url.pathname).toBe('/api/agent-runs')
    expect(url.searchParams.getAll('status')).toEqual(['review', 'failed'])
    expect(url.searchParams.get('task_id')).toBe('t1')
    expect(url.searchParams.get('limit')).toBe('20')
  })

  it('creates a run with the idempotency key', async () => {
    const body = {
      parent_run_id: 'run-1',
      start_from: 'base',
      relation: 'replication',
    } as const

    await agentRunsApi.create(body, 'key-1')

    expect(lastCall()).toMatchObject({ url: '/api/agent-runs', method: 'POST' })
    expect(lastCall().headers).toMatchObject({
      'Idempotency-Key': 'key-1',
      'Content-Type': 'application/json',
      Authorization: 'Bearer test-token',
    })
    expect(JSON.parse(lastCall().body)).toEqual(body)
  })

  it.each([
    ['feedback', () => agentRunsApi.feedback('r', '直して'), { message: '直して' }],
    ['resume', () => agentRunsApi.resume('r', { max_cost_usd: 3 }), { max_cost_usd: 3 }],
    ['accept', () => agentRunsApi.accept('r', {}), {}],
  ])('posts %s to the run', async (action, send, body) => {
    await send()

    expect(lastCall()).toMatchObject({ url: `/api/agent-runs/r/${action}`, method: 'POST' })
    expect(JSON.parse(lastCall().body)).toEqual(body)
  })

  it('cancels without a body and reads the rest', async () => {
    await agentRunsApi.cancel('r')
    expect(lastCall()).toMatchObject({ url: '/api/agent-runs/r/cancel', method: 'POST' })
    await agentRunsApi.get('r')
    expect(lastCall().url).toBe('/api/agent-runs/r')
    // The id comes from the address of the page.
    await agentRunsApi.get('../agent-workers')
    expect(lastCall().url).toBe('/api/agent-runs/..%2Fagent-workers')
    await agentRunsApi.cancel('../x')
    expect(lastCall().url).toBe('/api/agent-runs/..%2Fx/cancel')
    await agentRunsApi.summary()
    expect(lastCall().url).toBe('/api/agent-runs/summary')
    await agentRunsApi.context('t 1')
    expect(lastCall().url).toBe('/api/agent-runs/context?task_id=t%201')
    await agentRunsApi.workers()
    expect(lastCall().url).toBe('/api/agent-workers')
  })
})
