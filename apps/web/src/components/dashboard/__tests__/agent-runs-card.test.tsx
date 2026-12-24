// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { render, screen } from '@testing-library/react'

import { makeSummary } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { AgentRunsCard } from '../agent-runs-card'

const mockUseSummary = jest.fn()

jest.mock('@/hooks/use-agent-runs', () => ({ useAgentRunSummary: () => mockUseSummary() }))

describe('AgentRunsCard', () => {
  it('shows how many runs wait, and the newest with what was asked', () => {
    mockUseSummary.mockReturnValue({
      data: { waiting_count: 4, by_status: { review: 4 }, latest: [makeSummary()] },
    })
    render(<AgentRunsCard />)
    expect(screen.getByText('4')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: /誤差を測る/ })
    expect(link).toHaveAttribute('href', '/agent-runs/run-1')
    expect(link).toHaveTextContent('確認待ち')
    expect(link).toHaveTextContent('刻み幅を変えて測る')
  })

  it('says when nothing waits', () => {
    mockUseSummary.mockReturnValue({ data: { waiting_count: 0, by_status: {}, latest: [] } })
    render(<AgentRunsCard />)
    expect(screen.getByText('確認を待っている実行はありません')).toBeInTheDocument()
  })

  it('keeps the link when the count could not be read', () => {
    mockUseSummary.mockReturnValue({ data: undefined, isLoading: false })
    render(<AgentRunsCard />)
    expect(screen.queryByText('確認を待っている実行はありません')).toBeNull()
    expect(screen.getByRole('link', { name: 'すべて見る' })).toHaveAttribute('href', '/agent-runs')
  })
})
