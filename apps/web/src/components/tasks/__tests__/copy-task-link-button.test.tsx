// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import { CopyTaskLinkButton, taskPageUrl } from '../copy-task-link-button'

const mockToast = jest.fn()
const mockWriteText = jest.fn()

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}))
jest.mock('@/lib/logger', () => ({
  log: { error: jest.fn() },
}))

function setClipboard(value: unknown) {
  Object.defineProperty(navigator, 'clipboard', { value, configurable: true })
}

const expectedUrl = `${window.location.origin}/projects/project-1/goals/goal-1/tasks/task-1`

describe('CopyTaskLinkButton', () => {
  beforeEach(() => {
    jest.clearAllMocks()
    mockWriteText.mockResolvedValue(undefined)
    setClipboard({ writeText: mockWriteText })
  })

  it('builds the full URL of the task page', () => {
    expect(taskPageUrl('https://app.example', 'p', 'g', 't')).toBe(
      'https://app.example/projects/p/goals/g/tasks/t',
    )
  })

  it("copies the URL of the task's page", async () => {
    render(<CopyTaskLinkButton projectId="project-1" goalId="goal-1" taskId="task-1" />)

    fireEvent.click(screen.getByRole('button', { name: 'リンクをコピー' }))

    await waitFor(() => expect(mockWriteText).toHaveBeenCalledWith(expectedUrl))
    expect(mockToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'リンクをコピーしました' }),
    )
  })

  it('shows the link when it cannot be copied', async () => {
    mockWriteText.mockRejectedValue(new Error('denied'))
    render(<CopyTaskLinkButton projectId="project-1" goalId="goal-1" taskId="task-1" />)

    fireEvent.click(screen.getByRole('button', { name: 'リンクをコピー' }))

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'リンクをコピーできませんでした',
          description: expectedUrl,
          variant: 'destructive',
        }),
      ),
    )
  })

  it('shows the link when the browser has no clipboard', async () => {
    setClipboard(undefined)
    render(<CopyTaskLinkButton projectId="project-1" goalId="goal-1" taskId="task-1" />)

    fireEvent.click(screen.getByRole('button', { name: 'リンクをコピー' }))

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({ description: expectedUrl, variant: 'destructive' }),
      ),
    )
  })
})
