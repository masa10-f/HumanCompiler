// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

import { makeSummary, makeWorker } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { createWrapper } from '@/hooks/__tests__/helpers/test-utils'
import type { AgentRunListFilters } from '@/types/agent-run'
import AgentRunsPage from '../page'

const mockReplace = jest.fn()
const mockRouter = { replace: mockReplace }
let mockAuth = { loading: false, isAuthenticated: true }
const mockList = jest.fn()
const mockWorkers = jest.fn()

jest.mock('next/navigation', () => ({ useRouter: () => mockRouter }))
jest.mock('@/hooks/use-auth', () => ({ useAuth: () => mockAuth }))
jest.mock('@/components/layout/app-header', () => ({ AppHeader: () => null }))
jest.mock('@/lib/api', () => ({
  agentRunsApi: {
    list: (...args: unknown[]) => mockList(...args),
    workers: () => mockWorkers(),
  },
}))

const section = (name: string) => within(screen.getByRole('region', { name }))

describe('AgentRunsPage', () => {
  beforeEach(() => {
    jest.resetAllMocks()
    mockAuth = { loading: false, isAuthenticated: true }
    mockWorkers.mockResolvedValue({ items: [makeWorker()] })
    mockList.mockResolvedValue({ items: [], total: 0 })
  })

  it('puts the runs that wait for the user first', async () => {
    mockList.mockImplementation(async ({ status }: AgentRunListFilters) =>
      status?.includes('review')
        ? { items: [makeSummary()], total: 1 }
        : { items: [], total: 0 },
    )
    render(<AgentRunsPage />, { wrapper: createWrapper() })

    const link = await section('あなたの番').findByRole('link')
    expect(link).toHaveAttribute('href', '/agent-runs/run-1')
    expect(link).toHaveTextContent('誤差を測る')
    expect(link).toHaveTextContent('刻み幅を変えて測る')
    expect(await section('実行中').findByText('実行中のものはありません')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'あなたの番1',
      '実行中0',
      '終わったもの0',
    ])
  })

  it('turns pages, and leaves one that ran dry', async () => {
    let total = 21
    mockList.mockImplementation(async ({ status, offset = 0 }: AgentRunListFilters) => {
      if (!status?.includes('done')) return { items: [], total: 0 }
      const items = Array.from({ length: Math.max(0, Math.min(20, total - offset)) }, (_, i) =>
        makeSummary({ id: `run-${offset + i}`, status: 'done' }),
      )
      return { items, total }
    })
    render(<AgentRunsPage />, { wrapper: createWrapper() })
    const closed = section('終わったもの')
    expect(await closed.findAllByRole('link')).toHaveLength(20)

    total = 20
    fireEvent.click(closed.getByRole('button', { name: '次へ' }))
    await waitFor(() => expect(closed.queryByRole('button', { name: '次へ' })).toBeNull())
    expect(await closed.findAllByRole('link')).toHaveLength(20)
  })

  it('says which PC is silent, but not one whose token was revoked', async () => {
    mockWorkers.mockResolvedValue({
      items: [
        makeWorker({ id: 'w1', name: '机', online: false }),
        makeWorker({ id: 'w2', name: '計算機', notice: '今月の上限' }),
        makeWorker({ id: 'w3', name: '古い PC', online: false, connected: false }),
      ],
    })
    render(<AgentRunsPage />, { wrapper: createWrapper() })
    expect(await screen.findByText(/机 はオフラインです/)).toBeInTheDocument()
    expect(screen.getByText('計算機: 今月の上限')).toBeInTheDocument()
    expect(screen.queryByText(/古い PC/)).toBeNull()
  })

  it('sends a visitor to the login page and asks for nothing', () => {
    mockAuth = { loading: false, isAuthenticated: false }
    render(<AgentRunsPage />, { wrapper: createWrapper() })
    expect(mockReplace).toHaveBeenCalledWith(expect.stringMatching(/^\/login\?.*agent-runs/))
    expect(mockList).not.toHaveBeenCalled()
  })
})
