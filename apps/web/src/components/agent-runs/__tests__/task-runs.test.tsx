// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { render, screen, waitFor } from '@testing-library/react'

import { apiError, makeSummary } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { createWrapper } from '@/hooks/__tests__/helpers/test-utils'
import { TaskRuns } from '../task-runs'

const mockList = jest.fn()

jest.mock('@/lib/api', () => ({
  agentRunsApi: { list: (...args: unknown[]) => mockList(...args) },
}))

describe('TaskRuns', () => {
  it('shows nothing until the task has a run', async () => {
    mockList.mockResolvedValue({ items: [], total: 0 })
    const { container } = render(<TaskRuns taskId="task-1" />, { wrapper: createWrapper() })
    await waitFor(() => expect(mockList).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('tells the runs apart by what was asked, not by the task', async () => {
    mockList.mockResolvedValue({ items: [makeSummary()], total: 3 })
    render(<TaskRuns taskId="task-1" />, { wrapper: createWrapper() })
    const link = await screen.findByRole('link')
    expect(link).toHaveTextContent('刻み幅を変えて測る')
    expect(link).not.toHaveTextContent('誤差を測る')
    expect(screen.getByText('ほかに 2 件あります。')).toBeInTheDocument()
    expect(mockList).toHaveBeenCalledWith({ task_id: 'task-1', limit: 20 })
  })

  it('says when the runs could not be read', async () => {
    mockList.mockRejectedValue(apiError(500, 'x'))
    render(<TaskRuns taskId="task-1" />, { wrapper: createWrapper() })
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})
