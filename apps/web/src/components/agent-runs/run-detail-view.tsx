// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useState, type ReactNode } from 'react';
import Link from 'next/link';
import { AlertTriangle, CircleHelp, Loader2, Square } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ConfirmationModal } from '@/components/ui/confirmation-modal';
import { useAgentWorkers, useCancelRun } from '@/hooks/use-agent-runs';
import {
  CLOSED_STATUSES,
  formatRunTime,
  formatUsd,
  latestResult,
  RELATION_LABELS,
  turnErrorLabel,
} from '@/lib/agent-runs';
import { taskPagePath } from '@/lib/tasks/task-paths';
import type { AgentRunDetail } from '@/types/agent-run';
import { RunErrorText } from './error-text';
import { RunActions, UnsentText } from './run-actions';
import { RunComparison } from './run-comparison';
import { MissingArtifactsWarning, RunFactsView } from './run-facts-view';
import { RunListItem } from './run-list-item';
import { RunQuestionView } from './run-question-view';
import { RunResultView } from './run-result-view';
import { RunSpecView } from './run-spec-view';
import { RunStatusBadge } from './run-status-badge';
import { RunTurnHistory } from './run-turn-history';

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section
      aria-label={title}
      className="space-y-4 rounded-lg border bg-card p-4 text-card-foreground sm:p-6"
    >
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Folded({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="rounded-lg border bg-card p-4 text-card-foreground sm:px-6">
      <summary className="cursor-pointer font-semibold">{title}</summary>
      <div className="mt-4">{children}</div>
    </details>
  );
}

function Notice({ children }: { children: ReactNode }) {
  return (
    <div className="flex gap-2 rounded-lg border border-amber-400/50 bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

function CancelButton({ run, offline }: { run: AgentRunDetail; offline: boolean }) {
  const [asking, setAsking] = useState(false);
  const cancel = useCancelRun(run.id);
  const working = run.status === 'running' || run.status === 'waiting_job';
  const description = !working
    ? 'この実行を中止して終わりにします。元には戻せません。'
    : offline
      ? 'PC がオフラインです。PC が戻ったときに止まります。'
      : '止まるまで30秒ほどかかることがあります。途中までの作業は PC に残ります。';
  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={working && run.cancel_requested}
        onClick={() => setAsking(true)}
      >
        <Square className="mr-2 h-4 w-4" />
        中止
      </Button>
      <RunErrorText error={cancel.error} />
      <ConfirmationModal
        isOpen={asking}
        onClose={() => setAsking(false)}
        onConfirm={() => cancel.mutate(undefined, { onSettled: () => setAsking(false) })}
        title="実行を中止"
        description={description}
        confirmText="中止する"
        cancelText="戻る"
        variant="destructive"
        loading={cancel.isPending}
      />
    </div>
  );
}

function Progress({ run }: { run: AgentRunDetail }) {
  return (
    <Panel title="今していること">
      {run.progress.length === 0 ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          まだ連絡がありません
        </p>
      ) : (
        <ol className="max-h-64 space-y-1 overflow-y-auto text-sm">
          {[...run.progress].reverse().map((entry, index) => (
            <li key={index} className="flex gap-3">
              <span className="shrink-0 text-xs leading-5 text-muted-foreground">
                {formatRunTime(entry.at)}
              </span>
              <span className="min-w-0 break-words">{entry.text}</span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}

/** Everything about one run, and what the user can do with it now. */
export function RunDetailView({ run }: { run: AgentRunDetail }) {
  const workers = useAgentWorkers();
  // Another tab can take the run to a state without a form for it: the text
  // stays here, and is back in the form when the run waits for the user again.
  const [text, setText] = useState('');
  const worker = workers.data?.find((item) => item.id === run.worker_id);
  const offline = worker !== undefined && !worker.online;
  const closed = (CLOSED_STATUSES as readonly string[]).includes(run.status);
  const onWorker =
    run.status === 'queued' || run.status === 'running' || run.status === 'waiting_job';
  const turn = run.turns.at(-1);
  const found = latestResult(run);
  const taskHref =
    run.project_id && run.task_goal_id && run.task_id
      ? taskPagePath(run.project_id, run.task_goal_id, run.task_id)
      : null;
  const facts = turn?.facts ?? found?.turn.facts ?? null;
  const hasActions = !onWorker && run.status !== 'needs_input';
  const takesText =
    run.status === 'review' || run.status === 'failed' || run.status === 'interrupted';

  return (
    <div className="space-y-4">
      <header className="space-y-3 rounded-lg border bg-card p-4 text-card-foreground sm:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <RunStatusBadge status={run.status} />
          {run.relation && (
            <Badge variant="outline">{RELATION_LABELS[run.relation]}</Badge>
          )}
        </div>
        <h1 className="break-words text-2xl font-bold">{run.title}</h1>
        <dl className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
          {run.task_id && (
            <div className="flex min-w-0 gap-1">
              <dt className="shrink-0">タスク</dt>
              <dd className="min-w-0 break-words">
                {taskHref ? (
                  <Link href={taskHref} className="text-primary underline underline-offset-2">
                    {run.task_title}
                  </Link>
                ) : (
                  run.task_title
                )}
              </dd>
            </div>
          )}
          <div className="flex min-w-0 gap-1">
            <dt className="shrink-0">場所</dt>
            <dd className="min-w-0 break-words">
              {run.worker_name} › {run.workspace} › {run.repo}
            </dd>
          </div>
          {run.branch && (
            <div className="flex min-w-0 gap-1">
              <dt className="shrink-0">ブランチ</dt>
              <dd className="break-all font-mono text-xs leading-5">{run.branch}</dd>
            </div>
          )}
          <div className="flex gap-1">
            <dt>費用</dt>
            <dd>
              {formatUsd(run.total_cost_usd)}（1回の上限 {formatUsd(run.max_cost_usd)}）
            </dd>
          </div>
          <div className="flex gap-1">
            <dt>依頼</dt>
            <dd>{formatRunTime(run.created_at)}</dd>
          </div>
        </dl>
        {!closed && <CancelButton run={run} offline={offline} />}
      </header>

      {run.cancel_requested && !closed && (
        <Notice>
          {offline
            ? '中止を依頼しました。PC が戻ったときに止まります。'
            : '中止を依頼しました。止まるのを待っています。'}
        </Notice>
      )}
      {onWorker && !run.cancel_requested && offline && (
        <Notice>
          {run.worker_name} はオフラインです。
          {run.status === 'queued' && 'PC が戻ったときに始まります。'}
        </Notice>
      )}
      {run.status === 'queued' && !offline && worker?.notice && (
        <Notice>
          {run.worker_name} からのお知らせ: {worker.notice}
        </Notice>
      )}
      {run.status === 'failed' && (
        <Notice>
          <p>{turnErrorLabel(turn?.error_code ?? null)}</p>
          {turn?.error_message && (
            <p className="whitespace-pre-wrap text-xs">{turn.error_message}</p>
          )}
        </Notice>
      )}
      {run.status === 'interrupted' && (
        <Notice>
          PC からの連絡が途絶えました。続きから再開できます。中止すると、ここで終わりにします。
        </Notice>
      )}

      {run.status === 'needs_input' && turn?.question && (
        <Panel title="エージェントからの質問">
          <RunQuestionView question={turn.question} />
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <CircleHelp className="h-4 w-4 shrink-0" />
            この画面からの回答には、まだ対応していません。
          </p>
        </Panel>
      )}
      {onWorker && run.status !== 'queued' && <Progress run={run} />}

      {found && (
        <Panel title="結果">
          {!found.current && (
            <p className="text-sm text-muted-foreground">
              {found.turn.seq}回目の結果です。その後の結果は、まだありません。
            </p>
          )}
          <MissingArtifactsWarning facts={found.turn.facts} />
          <RunResultView result={found.result} />
        </Panel>
      )}
      {run.parent_run_id && (
        <Panel title="元の実行との比較">
          <RunComparison run={run} />
        </Panel>
      )}
      {text && !takesText && <UnsentText text={text} onDiscard={() => setText('')} />}
      {hasActions && (
        <Panel title="次にすること">
          <RunActions run={run} text={text} onTextChange={setText} />
        </Panel>
      )}
      {run.children.length > 0 && (
        <Panel title="この実行の追試">
          <p className="text-sm text-muted-foreground">
            開くと、この実行と数値を並べて比べられます。
          </p>
          <ul className="space-y-2">
            {run.children.map((child) => (
              <li key={child.id}>
                <RunListItem run={child} showTask={false} />
              </li>
            ))}
          </ul>
        </Panel>
      )}
      {facts && Object.keys(facts).length > 0 && (
        <Folded title="ワーカーが測った事実">
          <RunFactsView facts={facts} />
        </Folded>
      )}
      <Folded title="渡した依頼">
        <RunSpecView spec={run.spec} />
      </Folded>
      <Folded title={`履歴（${run.turns.length}回）`}>
        <RunTurnHistory run={run} />
      </Folded>
    </div>
  );
}
