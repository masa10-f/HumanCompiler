// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen } from '@testing-library/react'

import { apiError, makeRun } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { createWrapper } from '@/hooks/__tests__/helpers/test-utils'
import type { AgentRunDetail } from '@/types/agent-run'
import AgentRunPage from '../page'

const mockReplace = jest.fn()
const mockRouter = { replace: mockReplace }
let mockAuth = { loading: false, isAuthenticated: true }
const mockGet = jest.fn()

jest.mock('next/navigation', () => ({
  useRouter: () => mockRouter,
  useParams: () => ({ id: 'run-1' }),
}))
jest.mock('@/hooks/use-auth', () => ({ useAuth: () => mockAuth }))
jest.mock('@/components/layout/app-header', () => ({ AppHeader: () => null }))
jest.mock('@/components/agent-runs/run-detail-view', () => ({
  RunDetailView: ({ run }: { run: AgentRunDetail }) => <div>detail:{run.id}</div>,
}))
jest.mock('@/lib/api', () => ({
  agentRunsApi: { get: (...args: unknown[]) => mockGet(...args) },
}))

describe('AgentRunPage', () => {
  beforeEach(() => {
    jest.resetAllMocks()
    mockAuth = { loading: false, isAuthenticated: true }
  })

  it('shows the run', async () => {
    mockGet.mockResolvedValue(makeRun())
    render(<AgentRunPage />, { wrapper: createWrapper() })
    expect(await screen.findByText('detail:run-1')).toBeInTheDocument()
    expect(mockGet).toHaveBeenCalledWith('run-1')
  })

  it('says when there is no such run, and can try again', async () => {
    mockGet.mockRejectedValueOnce(apiError(404, 'Run not found'))
    mockGet.mockResolvedValue(makeRun())
    render(<AgentRunPage />, { wrapper: createWrapper() })
    expect(await screen.findByRole('alert')).toHaveTextContent('実行が見つかりません。')
    fireEvent.click(screen.getByRole('button', { name: '再試行' }))
    expect(await screen.findByText('detail:run-1')).toBeInTheDocument()
  })

  it('comes back here after the login', () => {
    mockAuth = { loading: false, isAuthenticated: false }
    render(<AgentRunPage />, { wrapper: createWrapper() })
    const [path] = mockReplace.mock.calls[0]!
    expect(decodeURIComponent(path)).toMatch('/agent-runs/run-1')
    expect(mockGet).not.toHaveBeenCalled()
  })
})
