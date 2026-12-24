// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'

import { apiError, makeRun, makeWorker } from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { createTestQueryClient, createWrapper } from '@/hooks/__tests__/helpers/test-utils'
import { RunRequestDialog } from '../run-request-dialog'

const mockApi = { workers: jest.fn(), context: jest.fn(), create: jest.fn() }

jest.mock('@/lib/api', () => ({
  agentRunsApi: {
    workers: () => mockApi.workers(),
    context: (...args: unknown[]) => mockApi.context(...args),
    create: (...args: unknown[]) => mockApi.create(...args),
  },
}))

const context = {
  project_title: '数値計算',
  goal_title: '精度',
  task_title: '誤差を測る',
  note_markdown: '背景の文',
}
const onRequested = jest.fn()

function open(queryClient = createTestQueryClient()) {
  render(
    <RunRequestDialog taskId="task-1" projectId="project-1" onRequested={onRequested}>
      <button type="button">依頼</button>
    </RunRequestDialog>,
    { wrapper: createWrapper(queryClient) },
  )
  fireEvent.click(screen.getByRole('button', { name: '依頼' }))
}

const instructions = () => screen.findByLabelText('指示')
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

async function toConfirmation() {
  fireEvent.change(await instructions(), { target: { value: '測って' } })
  press('渡す内容を確認')
  await screen.findByRole('heading', { name: '渡す内容の確認' })
}

describe('RunRequestDialog', () => {
  beforeEach(() => {
    jest.resetAllMocks()
    mockApi.workers.mockResolvedValue({ items: [makeWorker()] })
    mockApi.context.mockResolvedValue({ context, truncated: false })
    mockApi.create.mockResolvedValue(makeRun({ id: 'run-9' }))
  })

  it('shows what the agent gets, then sends exactly that', async () => {
    open()
    expect(await instructions()).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '渡す内容を確認' })).toBeDisabled()
    await toConfirmation()

    expect(mockApi.context).toHaveBeenCalledWith('task-1')
    expect(screen.getByText('背景の文')).toBeInTheDocument()
    expect(screen.getByText('desktop › lab › solver')).toBeInTheDocument()
    expect(mockApi.create).not.toHaveBeenCalled()

    press('この内容で依頼')
    await waitFor(() => expect(onRequested).toHaveBeenCalledWith(makeRun({ id: 'run-9' })))
    expect(mockApi.create.mock.calls[0]![0]).toEqual({
      worker_id: 'worker-1',
      workspace: 'lab',
      repo: 'solver',
      task_id: 'task-1',
      spec: {
        instructions: '測って',
        question: null,
        method: null,
        supports_if: null,
        refutes_if: null,
        parameters: [],
        context,
      },
    })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('can leave the note out', async () => {
    open()
    await toConfirmation()
    fireEvent.click(screen.getByLabelText('ノートを渡す'))
    expect(screen.queryByText('背景の文')).toBeNull()
    press('この内容で依頼')
    await waitFor(() => expect(mockApi.create).toHaveBeenCalled())
    expect(mockApi.create.mock.calls[0]![0].spec.context.note_markdown).toBe('')
  })

  it('reads the note again after going back', async () => {
    open()
    await toConfirmation()
    press('戻って直す')
    expect(await instructions()).toHaveValue('測って')
    mockApi.context.mockResolvedValue({
      context: { ...context, note_markdown: '直した文' },
      truncated: true,
    })
    press('渡す内容を確認')
    expect(await screen.findByText('直した文')).toBeInTheDocument()
    expect(screen.getByText(/終わりの部分は渡りません/)).toBeInTheDocument()
  })

  it('keeps everything when sending fails, and sends it with the same key', async () => {
    mockApi.create.mockRejectedValueOnce(apiError(422, 'The workspace has no such repo'))
    open()
    await toConfirmation()
    press('この内容で依頼')
    expect(await screen.findByRole('alert')).toHaveTextContent('ワークスペースの設定')
    press('この内容で依頼')
    await waitFor(() => expect(onRequested).toHaveBeenCalled())
    const [first, second] = mockApi.create.mock.calls
    expect(second).toEqual(first)
  })

  describe('when the workers are read again while the user confirms', () => {
    const chosen = makeWorker().workspaces[0]!
    const other = makeWorker({
      id: 'worker-2',
      name: 'laptop',
      workspaces: [{ ...chosen, default_repo: 'other', repos: ['other'] }],
    })

    async function confirmThen(items: unknown[]) {
      const queryClient = createTestQueryClient()
      mockApi.workers.mockResolvedValue({ items: [makeWorker(), other] })
      open(queryClient)
      await toConfirmation()
      mockApi.workers.mockResolvedValue({ items })
      await act(() => queryClient.refetchQueries())
    }

    it.each([
      ['the chosen PC is gone', [other]],
      ['its token was revoked', [makeWorker({ connected: false }), other]],
      ['every PC is gone', []],
      ['the repo is gone', [makeWorker({ workspaces: [{ ...chosen, repos: ['x'] }] }), other]],
      [
        'its cost limit changed',
        [makeWorker({ workspaces: [{ ...chosen, max_cost_usd_per_turn: 5 }] }), other],
      ],
    ])('does not send the request elsewhere: %s', async (_case, items) => {
      await confirmThen(items)

      expect(await screen.findByRole('alert')).toHaveTextContent('選び直してください')
      expect(screen.getByText('desktop › lab › solver')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'この内容で依頼' })).toBeDisabled()
    })

    it('still sends it to the chosen PC when that one only went offline', async () => {
      await confirmThen([other, makeWorker({ online: false })])

      press('この内容で依頼')
      await waitFor(() => expect(mockApi.create).toHaveBeenCalled())
      expect(mockApi.create.mock.calls[0]![0]).toMatchObject({
        worker_id: 'worker-1',
        workspace: 'lab',
        repo: 'solver',
      })
    })
  })

  it('keeps what was written when it is closed', async () => {
    open()
    fireEvent.change(await instructions(), { target: { value: '途中' } })
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    press('依頼')
    expect(await instructions()).toHaveValue('途中')
  })

  it('warns that the PC is offline, and still takes the request', async () => {
    mockApi.workers.mockResolvedValue({ items: [makeWorker({ online: false })] })
    open()
    expect(await screen.findByText(/今オフラインです/)).toBeInTheDocument()
    await toConfirmation()
    expect(screen.getByRole('button', { name: 'この内容で依頼' })).toBeEnabled()
  })

  it.each([
    ['no worker', []],
    ['a revoked worker', [makeWorker({ connected: false })]],
    [
      'only folders of other projects',
      [makeWorker({ workspaces: [{ ...makeWorker().workspaces[0]!, project_id: 'other' }] })],
    ],
  ])('points to the settings with %s', async (_case, items) => {
    mockApi.workers.mockResolvedValue({ items })
    open()
    expect(await screen.findByRole('link', { name: /実行ワーカー/ })).toHaveAttribute(
      'href',
      '/settings#agent-workers',
    )
    expect(screen.queryByLabelText('指示')).toBeNull()
  })

  it('makes the user choose a repo when the folder names no default', async () => {
    mockApi.workers.mockResolvedValue({
      items: [
        makeWorker({
          workspaces: [
            { ...makeWorker().workspaces[0]!, repos: ['a', 'b'], default_repo: null },
          ],
        }),
      ],
    })
    open()
    fireEvent.change(await instructions(), { target: { value: '測って' } })
    const next = screen.getByRole('button', { name: '渡す内容を確認' })
    expect(next).toBeDisabled()
    expect(next).toHaveAttribute('title', 'リポジトリを選んでください。')
  })
})
