// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { formatJapaneseDate } from './date-utils';
import { ApiError, getErrorMessage } from './errors';
import type {
  AgentRunDetail,
  AgentRunMetric,
  AgentRunParameter,
  AgentRunRelation,
  AgentRunResult,
  AgentRunSpec,
  AgentRunStatus,
  AgentRunTurn,
  AgentRunVerdict,
} from '@/types/agent-run';

/** The runs that wait for the user, as the API's summary counts them. */
export const WAITING_STATUSES = [
  'needs_input',
  'review',
  'failed',
  'interrupted',
] as const satisfies readonly AgentRunStatus[];

export const ACTIVE_STATUSES = [
  'queued',
  'running',
  'waiting_job',
] as const satisfies readonly AgentRunStatus[];

export const CLOSED_STATUSES = [
  'done',
  'cancelled',
] as const satisfies readonly AgentRunStatus[];

export const RUN_STATUS_LABELS: Record<AgentRunStatus, string> = {
  queued: '待機中',
  running: '実行中',
  waiting_job: '計算待ち',
  needs_input: '質問あり',
  review: '確認待ち',
  failed: '失敗',
  interrupted: '中断',
  done: '完了',
  cancelled: '中止',
};

export const RELATION_LABELS: Record<AgentRunRelation, string> = {
  replication: '追試（同じ条件）',
  variation: '追試（条件を変更）',
};

/** Nothing to show for a request that had nothing to judge. */
export const VERDICT_LABELS: Record<AgentRunVerdict, string | null> = {
  supports: '支持',
  refutes: '否定',
  inconclusive: '判定できない',
  not_applicable: null,
};

/** The limits of the API's request models (agent_run_models.py). */
export const INSTRUCTIONS_MAX = 8000;
export const SPEC_TEXT_MAX = 4000;
export const PARAMETER_NAME_MAX = 200;
export const PARAMETER_VALUE_MAX = 1000;
export const PARAMETERS_MAX = 50;
export const NOTE_MARKDOWN_MAX = 50_000;

export function agentRunPath(runId: string): string {
  return `/agent-runs/${runId}`;
}

export function formatUsd(value: number): string {
  return `$${value.toFixed(2)}`;
}

/** Date and time, or '' when the API sent something else. */
export function formatRunTime(iso: string): string {
  try {
    return formatJapaneseDate(iso, true);
  } catch {
    return '';
  }
}

/** The last turn that ended with a result, and whether it is the newest turn. */
export function latestResult(
  run: AgentRunDetail
): { turn: AgentRunTurn; result: AgentRunResult; current: boolean } | null {
  for (let i = run.turns.length - 1; i >= 0; i -= 1) {
    const turn = run.turns[i]!;
    if (turn.result) {
      return { turn, result: turn.result, current: i === run.turns.length - 1 };
    }
  }
  return null;
}

// --- The request form ---------------------------------------------------------

/** A spec as the form holds it: every field is text while it is edited. */
export interface SpecDraft {
  instructions: string;
  question: string;
  method: string;
  supports_if: string;
  refutes_if: string;
  parameters: { name: string; value: string }[];
}

export const EMPTY_SPEC_DRAFT: SpecDraft = {
  instructions: '',
  question: '',
  method: '',
  supports_if: '',
  refutes_if: '',
  parameters: [],
};

export function specToDraft(spec: AgentRunSpec): SpecDraft {
  return {
    instructions: spec.instructions,
    question: spec.question ?? '',
    method: spec.method ?? '',
    supports_if: spec.supports_if ?? '',
    refutes_if: spec.refutes_if ?? '',
    parameters: (spec.parameters ?? []).map(({ name, value }) => ({
      name,
      value: String(value),
    })),
  };
}

const NUMBER = /^-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?$/;

/**
 * `0.5` and `true` become a number and a boolean. What a number cannot hold
 * exactly as it is written (a long seed, `007`) stays text.
 */
export function parameterValue(text: string): AgentRunParameter['value'] {
  const value = text.trim();
  if (value === 'true') return true;
  if (value === 'false') return false;
  if (NUMBER.test(value)) {
    const number = Number(value);
    const exact = !Number.isInteger(number) || Number.isSafeInteger(number);
    if (Number.isFinite(number) && exact) return number;
  }
  return value;
}

export function draftToSpec(
  draft: SpecDraft,
  context: AgentRunSpec['context']
): AgentRunSpec {
  const optional = (value: string) => (value.trim() ? value.trim() : null);
  return {
    instructions: draft.instructions.trim(),
    question: optional(draft.question),
    method: optional(draft.method),
    supports_if: optional(draft.supports_if),
    refutes_if: optional(draft.refutes_if),
    parameters: draft.parameters
      .filter(({ name }) => name.trim())
      .map(({ name, value }) => ({ name: name.trim(), value: parameterValue(value) })),
    context,
  };
}

/** Why the draft cannot be sent yet, or null when it can. */
export function specDraftProblem(draft: SpecDraft): string | null {
  if (!draft.instructions.trim()) return '指示を書いてください。';
  if (draft.instructions.trim().length > INSTRUCTIONS_MAX) {
    return `指示は${INSTRUCTIONS_MAX}文字までにしてください。`;
  }
  if (draft.parameters.some(({ name, value }) => !name.trim() && value.trim())) {
    return '名前のないパラメータがあります。';
  }
  return null;
}

// --- Parent and repeat side by side -------------------------------------------

export interface MetricPair {
  name: string;
  parent: AgentRunMetric | null;
  child: AgentRunMetric | null;
  /** child − parent, when both are numbers in the same unit. */
  difference: number | null;
}

/** A metric's value as a number. A string like "0.31" counts too. */
function metricNumber(metric: AgentRunMetric): number | null {
  if (typeof metric.value === 'number') return metric.value;
  const text = metric.value.trim();
  return NUMBER.test(text) ? Number(text) : null;
}

/**
 * Pairs the metrics of a run and its repeat by name. When a name comes several
 * times, the same condition goes together first, then the order decides: a
 * varied repeat may measure the same thing under another condition.
 */
export function pairMetrics(
  parent: AgentRunMetric[],
  child: AgentRunMetric[]
): MetricPair[] {
  const left: (AgentRunMetric | null)[] = [...parent];
  const partner = new Map<AgentRunMetric, AgentRunMetric>();
  const match = (same: (a: AgentRunMetric, b: AgentRunMetric) => boolean) => {
    for (const own of child) {
      if (partner.has(own)) continue;
      const index = left.findIndex((other) => other !== null && same(other, own));
      if (index >= 0) {
        partner.set(own, left[index]!);
        left[index] = null;
      }
    }
  };
  const name = (metric: AgentRunMetric) => metric.name.trim().toLowerCase();
  match(
    (a, b) => name(a) === name(b) && (a.condition ?? '') === (b.condition ?? '')
  );
  match((a, b) => name(a) === name(b));

  const pairs = child.map((own): MetricPair => {
    const other = partner.get(own) ?? null;
    const from = other && metricNumber(other);
    const to = metricNumber(own);
    const comparable =
      other !== null &&
      from !== null &&
      to !== null &&
      (other.unit ?? '') === (own.unit ?? '');
    return {
      name: own.name,
      parent: other,
      child: own,
      difference: comparable ? to - from : null,
    };
  });
  const unmatched = left
    .filter((metric): metric is AgentRunMetric => metric !== null)
    .map((metric) => ({
      name: metric.name,
      parent: metric,
      child: null,
      difference: null,
    }));
  return [...pairs, ...unmatched];
}

// --- Errors -------------------------------------------------------------------

/** What stopped a turn, for the codes the worker is specified to send. */
const TURN_ERROR_LABELS: ReadonlyMap<string, string> = new Map([
  [
    'credit_exhausted',
    'API のクレジットが足りません。補充されたら「続きから」で再開できます。',
  ],
  [
    'workspace_not_found',
    'PC の設定に、このワークスペースがありません。ワーカーの設定を確認してください。',
  ],
]);

export function turnErrorLabel(code: string | null): string {
  if (!code) return 'エラーで止まりました。';
  return TURN_ERROR_LABELS.get(code) ?? `エラーで止まりました（${code}）。`;
}

/** Japanese text for the detail strings the agent runs API sends. */
const KNOWN_DETAILS: readonly (readonly [RegExp, (match: RegExpMatchArray) => string])[] = [
  [/^Run not found$/, () => '実行が見つかりません。'],
  [
    /^The note can show at most (\d+) images; leave out (\d+) of the (\d+) figures$/,
    ([, limit, over, added]) =>
      `ノートに載せられる画像は${limit}枚までです。図${added}枚のうち${over}枚の行を消してください。`,
  ],
  [
    /^max_cost_usd is over the workspace's limit of ([\d.]+) USD a turn$/,
    ([, limit]) => `費用の上限は、1回あたり$${limit}までにしてください。`,
  ],
  [
    /^The parent run has no (?:base|head) commit to start from$/,
    () => '元の実行に出発点のコミットが残っていないため、追試できません。',
  ],
  [
    /^(?:The worker does not offer the workspace|The workspace (?:now )?belongs to another project|The workspace has no such repo|The worker no longer offers the parent run's repo|Unknown worker_id)/,
    () =>
      'PC 側のワークスペースの設定が変わっています。画面を更新して、もう一度お試しください。',
  ],
  [
    /^The run's task and project no longer exist/,
    () =>
      'タスクとプロジェクトが削除されています。ノートに書かずに完了にしてください。',
  ],
  [/^The run's task no longer exists$/, () => 'タスクが削除されています。'],
];

const STALE =
  '実行の状態が、画面を開いた後に変わっていました。最新の状態に更新しました。';

/** The `detail` of an API error: a string, or null. */
function errorDetail(error: ApiError): string | null {
  const data = error.context?.responseData as { detail?: unknown } | undefined;
  return typeof data?.detail === 'string' ? data.detail : null;
}

/** A readable message for a failed request about a run. */
export function runErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const detail = errorDetail(error);
    for (const [pattern, text] of KNOWN_DETAILS) {
      const match = detail?.match(pattern);
      if (match) return text(match);
    }
    if (error.statusCode === 409) return STALE;
    if (error.statusCode === 422 && detail === null) {
      return '入力内容に問題があります。確認して、もう一度お試しください。';
    }
  }
  return getErrorMessage(error instanceof Error ? error : new Error(String(error)));
}
