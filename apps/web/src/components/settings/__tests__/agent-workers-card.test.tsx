// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { render, screen } from '@testing-library/react'

import { apiError, makeWorker } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { AgentWorkersCard } from '../agent-workers-card'

const mockUseWorkers = jest.fn()

jest.mock('@/hooks/use-agent-runs', () => ({ useAgentWorkers: () => mockUseWorkers() }))
jest.mock('@/hooks/use-project-query', () => ({
  useProjectOptions: () => ({ data: [{ id: 'project-1', title: '数値計算' }] }),
}))

describe('AgentWorkersCard', () => {
  it('lists the workers with their folders and limits', () => {
    mockUseWorkers.mockReturnValue({
      data: [
        makeWorker({ notice: '今月の上限に届きました' }),
        makeWorker({ id: 'w2', name: 'laptop', online: false, workspaces: [] }),
        makeWorker({ id: 'w3', name: 'old', connected: false }),
      ],
    })
    render(<AgentWorkersCard />)
    const [first, second, third] = screen
      .getAllByRole('heading', { level: 3 })
      .filter((heading) => ['desktop', 'laptop', 'old'].includes(heading.textContent!))
      .map((heading) => heading.closest('li')!)
    expect(first).toHaveTextContent('オンライン')
    expect(first).toHaveTextContent('数値計算')
    expect(first).toHaveTextContent('1回 $10.00、60分まで')
    expect(first).toHaveTextContent('今月の上限に届きました')
    expect(second).toHaveTextContent('オフライン')
    expect(second).toHaveTextContent('作業できるフォルダがありません')
    expect(third).toHaveTextContent('トークン失効')
  })

  it('explains how to connect the first one', () => {
    mockUseWorkers.mockReturnValue({ data: [] })
    render(<AgentWorkersCard />)
    expect(screen.getByText('つながっている PC はありません')).toBeInTheDocument()
    expect(screen.getByText('runs:execute')).toBeInTheDocument()
    expect(screen.getByText('http://localhost:8000')).toBeInTheDocument()
  })

  it('says when the workers could not be read', () => {
    mockUseWorkers.mockReturnValue({ data: undefined, error: apiError(500, 'x') })
    render(<AgentWorkersCard />)
    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText('つながっている PC はありません')).toBeNull()
  })
})
