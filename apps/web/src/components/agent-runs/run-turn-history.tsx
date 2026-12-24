// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { formatRunTime, formatUsd, turnErrorLabel } from '@/lib/agent-runs';
import type {
  AgentRunDetail,
  AgentRunOutcome,
  AgentRunTurn,
  AgentRunTurnKind,
} from '@/types/agent-run';
import { RunFactsView } from './run-facts-view';
import { RunQuestionView } from './run-question-view';
import { RunResultView } from './run-result-view';

const KIND_LABELS: Record<AgentRunTurnKind, string> = {
  initial: '依頼',
  feedback: 'フィードバック',
  answer: '回答',
  resume: '続きから再開',
};

const OUTCOME_LABELS: Record<AgentRunOutcome, string> = {
  result: '結果が出た',
  question: '質問で止まった',
  job_approval: '計算の承認を待った',
  error: 'エラーで止まった',
  interrupted: '連絡が途絶えた',
  cancelled: '中止した',
};

function Turn({ turn }: { turn: AgentRunTurn }) {
  return (
    <li className="space-y-2 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">
          {turn.seq}. {KIND_LABELS[turn.kind]}
        </span>
        {turn.outcome && (
          <span className="text-muted-foreground">{OUTCOME_LABELS[turn.outcome]}</span>
        )}
        {turn.cost_usd !== null && (
          <span className="text-muted-foreground">{formatUsd(turn.cost_usd)}</span>
        )}
        <span className="text-xs text-muted-foreground">
          {formatRunTime(turn.finished_at ?? turn.created_at)}
        </span>
      </div>
      {turn.message && <p className="whitespace-pre-wrap break-words">{turn.message}</p>}
      {turn.error_code && (
        <div className="text-destructive">
          <p>{turnErrorLabel(turn.error_code)}</p>
          {turn.error_message && (
            <p className="whitespace-pre-wrap break-words text-xs">{turn.error_message}</p>
          )}
        </div>
      )}
      {turn.question && <RunQuestionView question={turn.question} />}
      {turn.result && (
        <details>
          <summary className="cursor-pointer text-primary">このときの結果</summary>
          <div className="mt-3">
            <RunResultView result={turn.result} />
          </div>
        </details>
      )}
      {turn.facts && Object.keys(turn.facts).length > 0 && (
        <details>
          <summary className="cursor-pointer text-primary">このとき測った事実</summary>
          <div className="mt-3">
            <RunFactsView facts={turn.facts} />
          </div>
        </details>
      )}
    </li>
  );
}

/** Every turn of the run, the newest first. */
export function RunTurnHistory({ run }: { run: AgentRunDetail }) {
  return (
    <ol className="space-y-2">
      {[...run.turns].reverse().map((turn) => (
        <Turn key={turn.id} turn={turn} />
      ))}
    </ol>
  );
}
