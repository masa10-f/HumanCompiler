// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import {
  apiError,
  makeResult,
  makeRun,
  makeTurn,
} from '@/hooks/__tests__/helpers/agent-run-fixtures'
import {
  ACTIVE_STATUSES,
  CLOSED_STATUSES,
  draftToSpec,
  EMPTY_SPEC_DRAFT,
  latestResult,
  pairMetrics,
  parameterValue,
  RUN_STATUS_LABELS,
  runErrorMessage,
  specDraftProblem,
  specToDraft,
  turnErrorLabel,
  WAITING_STATUSES,
} from '../agent-runs'

const context = { project_title: null, goal_title: null, task_title: 'T', note_markdown: '' }

describe('run statuses', () => {
  it('puts every status in exactly one section of the list', () => {
    const listed = [...WAITING_STATUSES, ...ACTIVE_STATUSES, ...CLOSED_STATUSES]
    expect([...listed].sort()).toEqual(Object.keys(RUN_STATUS_LABELS).sort())
  })
})

describe('parameterValue', () => {
  it.each([
    ['0.05', 0.05],
    [' 12 ', 12],
    ['-1.5e-3', -0.0015],
    ['true', true],
    ['false', false],
  ])('reads %p as a value of its own type', (text, value) => {
    expect(parameterValue(text)).toBe(value)
  })

  it.each(['007', '12345678901234567890', '1e999', '0x10', '1,000', 'Infinity', 'RK4', ''])(
    'keeps %p as it is written',
    (text) => {
      expect(parameterValue(text)).toBe(text)
    },
  )
})

describe('the request form', () => {
  it('sends empty fields as null and drops empty parameter rows', () => {
    const draft = {
      ...EMPTY_SPEC_DRAFT,
      instructions: ' 測る ',
      question: '  ',
      method: ' 比べる ',
      parameters: [
        { name: ' dt ', value: '0.1' },
        { name: '', value: ' ' },
      ],
    }
    expect(draftToSpec(draft, context)).toEqual({
      instructions: '測る',
      question: null,
      method: '比べる',
      supports_if: null,
      refutes_if: null,
      parameters: [{ name: 'dt', value: 0.1 }],
      context,
    })
  })

  it('gives a copied spec back unchanged', () => {
    const spec = {
      instructions: '測る',
      question: 'Q',
      method: null,
      supports_if: 'S',
      refutes_if: null,
      parameters: [
        { name: 'dt', value: 0.1 },
        { name: 'seed', value: '007' },
        { name: 'fast', value: true },
      ],
      context,
    }
    expect(draftToSpec(specToDraft(spec), context)).toEqual(spec)
  })

  it('says why a draft cannot be sent', () => {
    const draft = { ...EMPTY_SPEC_DRAFT, instructions: '測る' }
    expect(specDraftProblem(draft)).toBeNull()
    expect(specDraftProblem({ ...draft, instructions: ' ' })).toMatch('指示')
    expect(
      specDraftProblem({ ...draft, parameters: [{ name: '', value: '1' }] }),
    ).toMatch('パラメータ')
  })
})

describe('latestResult', () => {
  it('finds the last result under a newer turn that has none', () => {
    const first = makeTurn({ id: 't1', result: makeResult({ summary: '1回目' }) })
    const run = makeRun({
      turns: [first, makeTurn({ id: 't2', seq: 2, outcome: null, result: null })],
    })
    expect(latestResult(run)).toMatchObject({ turn: { id: 't1' }, current: false })
    expect(latestResult(makeRun())).toMatchObject({ current: true })
    expect(latestResult(makeRun({ turns: [] }))).toBeNull()
  })
})

describe('pairMetrics', () => {
  it('pairs by name and gives the difference', () => {
    const [pair] = pairMetrics(
      [{ name: '誤差', value: 0.2, unit: '%' }],
      [{ name: ' 誤差 ', value: '0.5', unit: '%' }],
    )
    expect(pair!.difference).toBeCloseTo(0.3)
  })

  it('does not subtract across units or from text', () => {
    const difference = (a: object, b: object) =>
      pairMetrics([{ name: 'x', value: 1, ...a }], [{ name: 'x', value: 2, ...b }])[0]!
        .difference
    expect(difference({ unit: 's' }, { unit: 'ms' })).toBeNull()
    expect(difference({ value: '約1' }, {})).toBeNull()
    expect(difference({ unit: null }, {})).toBe(1)
  })

  it('puts the same condition together before the order decides', () => {
    const pairs = pairMetrics(
      [
        { name: 'x', value: 1, condition: 'N=10' },
        { name: 'x', value: 2, condition: 'N=20' },
      ],
      [
        { name: 'x', value: 40, condition: 'N=40' },
        { name: 'x', value: 10, condition: 'N=10' },
      ],
    )
    expect(pairs.map(({ parent, child }) => [parent?.value, child?.value])).toEqual([
      [2, 40],
      [1, 10],
    ])
  })

  it('keeps what only one side measured', () => {
    const pairs = pairMetrics([{ name: 'a', value: 1 }], [{ name: 'b', value: 2 }])
    expect(pairs).toEqual([
      { name: 'b', parent: null, child: { name: 'b', value: 2 }, difference: null },
      { name: 'a', parent: { name: 'a', value: 1 }, child: null, difference: null },
    ])
  })
})

describe('messages', () => {
  it('says how many figures to leave out', () => {
    const error = apiError(
      422,
      'The note can show at most 50 images; leave out 2 of the 3 figures',
    )
    expect(runErrorMessage(error)).toBe(
      'ノートに載せられる画像は50枚までです。図3枚のうち2枚の行を消してください。',
    )
  })

  it('tells a conflict from a changed workspace', () => {
    expect(runErrorMessage(apiError(409, 'The run is running'))).toMatch('変わっていました')
    expect(
      runErrorMessage(apiError(409, 'The parent run has no base commit to start from')),
    ).toMatch('追試できません')
    expect(runErrorMessage(apiError(422, 'The workspace has no such repo'))).toMatch(
      'ワークスペースの設定',
    )
    expect(runErrorMessage(apiError(422, [{ msg: 'x' }]))).toMatch('入力内容')
  })

  it('names the known reasons a turn stopped, and shows the code of others', () => {
    expect(turnErrorLabel('credit_exhausted')).toMatch('クレジット')
    expect(turnErrorLabel('constructor')).toMatch('（constructor）')
    expect(turnErrorLabel(null)).toBe('エラーで止まりました。')
  })
})
