// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

import {
  apiError,
  makeResult,
  makeRun,
  makeSummary,
  makeTurn,
  makeWorker,
} from '@/hooks/__tests__/helpers/agent-run-fixtures'
import { createWrapper } from '@/hooks/__tests__/helpers/test-utils'
import type { AgentRunDetail, AgentRunStatus } from '@/types/agent-run'
import { RunDetailView } from '../run-detail-view'

const mockPush = jest.fn()
const mockApi = {
  get: jest.fn(),
  workers: jest.fn(),
  create: jest.fn(),
  feedback: jest.fn(),
  resume: jest.fn(),
  accept: jest.fn(),
  cancel: jest.fn(),
}

jest.mock('next/navigation', () => ({ useRouter: () => ({ push: mockPush }) }))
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
jest.mock('@/components/notes/attachment-image', () => ({
  AttachmentImage: ({ attachmentId }: { attachmentId: string }) => (
    <div data-testid="image">{attachmentId}</div>
  ),
}))

function show(run: AgentRunDetail) {
  const view = render(<RunDetailView run={run} />, { wrapper: createWrapper() })
  return { ...view, update: (next: AgentRunDetail) => view.rerender(<RunDetailView run={next} />) }
}

const button = (name: string) => screen.queryByRole('button', { name })
const tab = (name: string) => screen.queryByRole('tab', { name })
const openTab = (name: string) => {
  fireEvent.mouseDown(tab(name)!, { button: 0 })
}

beforeEach(() => {
  jest.resetAllMocks()
  mockApi.workers.mockResolvedValue({ items: [makeWorker()] })
})

describe('what each state offers', () => {
  it.each<[AgentRunStatus, string[]]>([
    ['queued', ['中止']],
    ['running', ['中止']],
    ['waiting_job', ['中止']],
    ['needs_input', ['中止']],
    ['review', ['中止', 'フィードバック', '追試する', '完了にする']],
    ['failed', ['中止', '続きから再開', '追試する']],
    ['interrupted', ['中止', '続きから再開', '追試する']],
    ['done', ['追試する']],
    ['cancelled', ['追試する']],
  ])('%s: %p', async (status, offered) => {
    show(makeRun({ status }))
    await waitFor(() => expect(mockApi.workers).toHaveBeenCalled())

    const all = ['中止', 'フィードバック', '続きから再開', '追試する', '完了にする']
    expect(all.filter((name) => button(name) ?? tab(name))).toEqual(
      all.filter((name) => offered.includes(name)),
    )
  })

  it('offers no repeat of a run that never began', () => {
    show(makeRun({ status: 'cancelled', base_commit: null, turns: [] }))
    expect(button('追試する')).toBeNull()
  })
})

describe('feedback', () => {
  const write = (text: string) =>
    fireEvent.change(screen.getByLabelText('直してほしいこと'), { target: { value: text } })

  it('keeps the text when sending fails', async () => {
    mockApi.feedback.mockRejectedValue(new Error('offline'))
    show(makeRun())
    write('軸を対数に')
    fireEvent.click(button('フィードバックを送る')!)

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByLabelText('直してほしいこと')).toHaveValue('軸を対数に')
    expect(button('フィードバックを送る')).toBeEnabled()
  })

  it('keeps the text while another tab is looked at', () => {
    show(makeRun())
    write('軸を対数に')
    openTab('完了にする')
    expect(tab('完了にする')).toHaveAttribute('aria-selected', 'true')
    openTab('フィードバック')
    expect(screen.getByLabelText('直してほしいこと')).toHaveValue('軸を対数に')
  })

  it.each<AgentRunStatus>(['queued', 'running', 'done'])(
    'shows the text as unsent when the run moved on elsewhere to %s',
    async (status) => {
      mockApi.feedback.mockRejectedValue(apiError(409, 'The run is running'))
      const { update } = show(makeRun())
      write('軸を対数に')
      fireEvent.click(button('フィードバックを送る')!)
      await screen.findByRole('alert')

      update(makeRun({ status }))
      expect(screen.getByLabelText('送られなかった文')).toHaveValue('軸を対数に')

      // Back in the form when the run waits for the user again.
      update(makeRun())
      expect(screen.queryByLabelText('送られなかった文')).toBeNull()
      expect(screen.getByLabelText('直してほしいこと')).toHaveValue('軸を対数に')

      update(makeRun({ status }))
      fireEvent.click(button('消す')!)
      expect(screen.queryByLabelText('送られなかった文')).toBeNull()
    },
  )

  it('leaves nothing behind once it is sent, even when the form goes first', async () => {
    let answer: (run: AgentRunDetail) => void = () => undefined
    mockApi.feedback.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const { update } = show(makeRun())
    write(' 軸を対数に ')
    fireEvent.click(button('フィードバックを送る')!)
    await waitFor(() => expect(mockApi.feedback).toHaveBeenCalledWith('run-1', '軸を対数に'))

    update(makeRun({ status: 'queued' }))
    answer(makeRun({ status: 'queued' }))
    update(makeRun({ status: 'failed' }))
    await waitFor(() => expect(screen.getByLabelText('伝えること（任意）')).toHaveValue(''))
  })
})

describe('closing', () => {
  it('writes the draft as edited, and completes the task when asked', async () => {
    mockApi.accept.mockResolvedValue(makeRun({ status: 'done' }))
    show(makeRun())
    openTab('完了にする')
    const note = screen.getByLabelText('ノートに書く文（Markdown）')
    expect(note).toHaveValue(makeRun().note_draft)
    fireEvent.change(note, { target: { value: '短く' } })
    fireEvent.click(screen.getByLabelText('タスクも完了にする'))
    fireEvent.click(button('完了にする')!)

    await waitFor(() =>
      expect(mockApi.accept).toHaveBeenCalledWith('run-1', {
        note_markdown: '短く',
        complete_task: true,
      }),
    )
  })

  it('can leave the note alone', async () => {
    mockApi.accept.mockResolvedValue(makeRun({ status: 'done' }))
    show(makeRun())
    openTab('完了にする')
    fireEvent.click(screen.getByLabelText('結果をタスクのログのノートに書く'))
    fireEvent.click(button('完了にする')!)
    await waitFor(() => expect(mockApi.accept).toHaveBeenCalledWith('run-1', {}))
  })

  it('says how many figures are too many and keeps the edited note', async () => {
    mockApi.accept.mockRejectedValue(
      apiError(422, 'The note can show at most 50 images; leave out 1 of the 2 figures'),
    )
    show(makeRun())
    openTab('完了にする')
    const note = screen.getByLabelText('ノートに書く文（Markdown）')
    fireEvent.change(note, { target: { value: '直した文' } })
    fireEvent.click(button('完了にする')!)
    expect(await screen.findByRole('alert')).toHaveTextContent('50枚まで')
    expect(note).toHaveValue('直した文')
  })
})

describe('repeating', () => {
  it('asks for the same conditions from the code the run began with', async () => {
    mockApi.create.mockResolvedValue(makeRun({ id: 'run-2' }))
    show(makeRun())
    openTab('追試する')
    fireEvent.click(button('追試を依頼')!)

    await waitFor(() => expect(mockPush).toHaveBeenCalledWith('/agent-runs/run-2'))
    expect(mockApi.create.mock.calls[0]![0]).toEqual({
      parent_run_id: 'run-1',
      start_from: 'base',
      relation: 'replication',
    })
  })

  it('copies the request to vary, with a next step, from the code it ended with', async () => {
    mockApi.create.mockResolvedValue(makeRun({ id: 'run-2' }))
    show(makeRun({ turns: [makeTurn({ result: makeResult({ next_steps: ['N を増やす'] }) })] }))
    openTab('追試する')
    fireEvent.click(screen.getByRole('radio', { name: /条件を変える/ }))
    fireEvent.click(button('N を増やす')!)
    fireEvent.change(screen.getByLabelText('パラメータ1の値'), { target: { value: '0.01' } })
    fireEvent.click(button('追試を依頼')!)

    await waitFor(() => expect(mockApi.create).toHaveBeenCalled())
    expect(mockApi.create.mock.calls[0]![0]).toMatchObject({
      relation: 'variation',
      start_from: 'head',
      share_parent_result: false,
      spec: {
        instructions: '刻み幅を変えて測る\n\n今回変えるところ: N を増やす',
        parameters: [{ name: 'dt', value: 0.01 }],
        context: makeRun().spec.context,
      },
    })
  })

  it('starts from the beginning when the run ended without a commit', async () => {
    mockApi.create.mockResolvedValue(makeRun({ id: 'run-2' }))
    show(makeRun({ status: 'cancelled', head_commit: null }))
    fireEvent.click(button('追試する')!)
    fireEvent.click(screen.getByRole('radio', { name: /条件を変える/ }))
    expect(screen.getByRole('radio', { name: /前回のコードの続きから/ })).toBeDisabled()
    fireEvent.click(button('追試を依頼')!)
    await waitFor(() =>
      expect(mockApi.create.mock.calls[0]![0]).toMatchObject({ start_from: 'base' }),
    )
  })
})

describe('resuming', () => {
  it('sends the message and a new limit, which the workspace bounds', async () => {
    mockApi.resume.mockResolvedValue(makeRun({ status: 'queued' }))
    show(
      makeRun({
        status: 'failed',
        turns: [
          makeTurn({
            outcome: 'error',
            result: null,
            error_code: 'credit_exhausted',
            error_message: 'low balance',
          }),
        ],
      }),
    )
    expect(screen.getAllByText(/クレジットが足りません/)[0]).toBeInTheDocument()
    await screen.findByText(/最大 \$10\.00/)

    const budget = screen.getByLabelText('1回の費用の上限（ドル）')
    fireEvent.change(budget, { target: { value: '11' } })
    expect(button('続きから再開')).toBeDisabled()
    fireEvent.change(budget, { target: { value: '5' } })
    fireEvent.change(screen.getByLabelText('伝えること（任意）'), {
      target: { value: '補充した' },
    })
    fireEvent.click(button('続きから再開')!)
    await waitFor(() =>
      expect(mockApi.resume).toHaveBeenCalledWith('run-1', {
        message: '補充した',
        max_cost_usd: 5,
      }),
    )
  })
})

describe('cancelling', () => {
  it('asks first', async () => {
    mockApi.cancel.mockResolvedValue(makeRun({ status: 'running', cancel_requested: true }))
    show(makeRun({ status: 'running' }))
    fireEvent.click(button('中止')!)
    expect(mockApi.cancel).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '中止する' }))
    await waitFor(() => expect(mockApi.cancel).toHaveBeenCalledWith('run-1'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('says that it waits for the PC', async () => {
    mockApi.workers.mockResolvedValue({ items: [makeWorker({ online: false })] })
    show(makeRun({ status: 'running', cancel_requested: true }))
    expect(await screen.findByText(/PC が戻ったときに止まります/)).toBeInTheDocument()
    expect(button('中止')).toBeDisabled()
  })
})

describe('what a run shows', () => {
  it('shows progress with the newest first, and an offline PC', async () => {
    mockApi.workers.mockResolvedValue({ items: [makeWorker({ online: false })] })
    show(
      makeRun({
        status: 'running',
        progress: [
          { at: '2026-12-24T01:00:00Z', text: '読む' },
          { at: '2026-12-24T01:01:00Z', text: '書く' },
        ],
      }),
    )
    expect(await screen.findByText(/desktop はオフラインです/)).toBeInTheDocument()
    const progress = screen.getByRole('region', { name: '今していること' })
    expect(within(progress).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringMatching('書く'),
      expect.stringMatching('読む'),
    ])
  })

  it('shows figures, those that did not arrive, and files the PC does not have', () => {
    const result = makeResult({
      figures: [
        { path: 'a.png', caption: '図A', attachment_id: 'figure-1' },
        { path: 'b.png', caption: '図B', attachment_id: null },
      ],
    })
    const facts = {
      artifacts: [
        { path: 'there.csv', exists: true },
        { path: 'gone.csv', exists: false },
      ],
    }
    show(makeRun({ turns: [makeTurn({ result, facts })] }))
    const panel = within(screen.getByRole('region', { name: '結果' }))
    expect(panel.getByTestId('image')).toHaveTextContent('figure-1')
    expect(panel.getByText(/図を受け取れませんでした/)).toBeInTheDocument()
    expect(panel.getByText('gone.csv')).toBeInTheDocument()
    expect(panel.queryByText('there.csv')).toBeNull()
  })

  it('shows numbers without the noise of floating point', () => {
    const metrics = [
      { name: 'a', value: 4.03 - 0.02, uncertainty: 0.1 + 0.2 },
      { name: 'b', value: 6.02e23 },
      { name: 'c', value: '0.10' },
    ]
    show(makeRun({ turns: [makeTurn({ result: makeResult({ metrics }) })] }))
    const rows = within(screen.getByRole('region', { name: '結果' })).getAllByRole('row')
    expect(rows.slice(1).map((row) => row.textContent)).toEqual([
      'a4.01 ± 0.3',
      'b6.02e+23',
      'c0.10',
    ])
  })

  it('shows the question, and one of an unknown shape as it came', () => {
    const asking = (question: Record<string, unknown>) =>
      makeRun({
        status: 'needs_input',
        turns: [makeTurn({ outcome: 'question', result: null, question })],
      })
    const { update } = show(
      asking({ questions: [{ question: 'どちら？', options: [{ label: 'A', description: '速い' }] }] }),
    )
    const panel = screen.getByRole('region', { name: 'エージェントからの質問' })
    expect(panel).toHaveTextContent('どちら？')
    expect(panel).toHaveTextContent('A — 速い')
    update(asking({ kind: 'new' }))
    expect(panel).toHaveTextContent('"kind": "new"')
  })

  it('puts a repeat next to the run it repeats', async () => {
    mockApi.get.mockResolvedValue(
      makeRun({ turns: [makeTurn({ result: makeResult({ verdict: 'refutes' }) })] }),
    )
    show(
      makeRun({
        id: 'run-2',
        parent_run_id: 'run-1',
        relation: 'replication',
        parent_result_shared: false,
        turns: [
          makeTurn({
            result: makeResult({ metrics: [{ name: '誤差', value: 0.25, unit: '%' }] }),
          }),
        ],
      }),
    )
    const table = await within(
      screen.getByRole('region', { name: '元の実行との比較' }),
    ).findByRole('table')
    expect(mockApi.get).toHaveBeenCalledWith('run-1')
    const rows = within(table).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('判定否定支持異なる')
    expect(rows[2]).toHaveTextContent('誤差0.2 %0.25 %+0.05')
  })

  it('lists its repeats by what was asked', () => {
    show(
      makeRun({
        status: 'done',
        children: [makeSummary({ id: 'run-2', relation: 'variation', excerpt: 'N を増やす' })],
      }),
    )
    const child = within(screen.getByRole('region', { name: 'この実行の追試' })).getByRole('link')
    expect(child).toHaveAttribute('href', '/agent-runs/run-2')
    expect(child).toHaveTextContent('N を増やす')
    expect(child).toHaveTextContent('追試（条件を変更）')
  })
})
