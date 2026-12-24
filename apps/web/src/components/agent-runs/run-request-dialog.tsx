// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useState, type ReactNode } from 'react';
import Link from 'next/link';
import { useMutation } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useAgentWorkers, useCreateAgentRun } from '@/hooks/use-agent-runs';
import { draftToSpec, EMPTY_SPEC_DRAFT, formatUsd, specDraftProblem } from '@/lib/agent-runs';
import { agentRunsApi } from '@/lib/api';
import type {
  AgentRunContextPreview,
  AgentRunDetail,
  AgentWorker,
  AgentWorkspace,
} from '@/types/agent-run';
import { RunErrorText } from './error-text';
import { RunSpecView } from './run-spec-view';
import { BudgetField, budgetBody, budgetProblem, SpecFields } from './spec-fields';

interface Place {
  /** Tells apart two workers that offer a workspace of the same name. */
  id: string;
  worker: AgentWorker;
  workspace: AgentWorkspace;
}

/** What the user confirms: where the run works, and what the agent is given. */
interface Confirmation {
  place: Place;
  repo: string;
  preview: AgentRunContextPreview;
}

/** Whether the folder is still offered as it was when the user chose it. */
function stillOffered({ place, repo }: Confirmation, places: Place[]): boolean {
  const now = places.find((item) => item.id === place.id)?.workspace;
  return (
    now !== undefined &&
    now.repos.includes(repo) &&
    now.max_cost_usd_per_turn === place.workspace.max_cost_usd_per_turn
  );
}

/** The folders a run on the project could work in. */
function placesFor(workers: AgentWorker[] | undefined, projectId: string): Place[] {
  return (workers ?? [])
    .filter((worker) => worker.connected)
    .flatMap((worker) =>
      worker.workspaces
        .filter((workspace) => workspace.project_id === projectId)
        .map((workspace) => ({
          id: `${worker.id}:${workspace.key}`,
          worker,
          workspace,
        }))
    );
}

interface RunRequestDialogProps {
  taskId: string;
  projectId: string;
  /** The button that opens the dialog. */
  children: ReactNode;
  onRequested?: (run: AgentRunDetail) => void;
}

/**
 * Asks for an agent run on a task, in two steps: what to do, then everything
 * the agent will be given, exactly as it is sent. The task's note may hold text
 * another agent wrote, so the user reads it before it goes out.
 */
export function RunRequestDialog({
  taskId,
  projectId,
  children,
  onRequested,
}: RunRequestDialogProps) {
  const [open, setOpen] = useState(false);
  // Kept here, above the dialog's content, so closing it by accident loses nothing.
  const [draft, setDraft] = useState(EMPTY_SPEC_DRAFT);
  const [placeId, setPlaceId] = useState<string | null>(null);
  const [repoName, setRepoName] = useState<string | null>(null);
  const [budget, setBudget] = useState<number | undefined>(undefined);
  const [withNote, setWithNote] = useState(true);
  // Fixed when the user goes on to confirm: the workers are read again
  // meanwhile, and that must not move the run to another PC.
  const [confirming, setConfirming] = useState<Confirmation | null>(null);

  const workersQuery = useAgentWorkers({ enabled: open });
  // Read when the user asks to see it, not from a cache: the note may have
  // just been edited.
  const loadContext = useMutation({
    mutationFn: (_target: Omit<Confirmation, 'preview'>) => agentRunsApi.context(taskId),
    onSuccess: (preview, target) => setConfirming({ ...target, preview }),
  });
  const createRun = useCreateAgentRun();

  const places = placesFor(workersQuery.data, projectId);
  const place = places.find((item) => item.id === placeId) ?? places[0] ?? null;
  const repos = place?.workspace.repos ?? [];
  const repo =
    repoName !== null && repos.includes(repoName)
      ? repoName
      : (place?.workspace.default_repo ?? null);
  const limit = place?.workspace.max_cost_usd_per_turn ?? null;

  const problem =
    specDraftProblem(draft) ??
    (repo === null ? 'リポジトリを選んでください。' : null) ??
    budgetProblem(budget, limit);
  const spec =
    confirming &&
    draftToSpec(draft, {
      ...confirming.preview.context,
      note_markdown: withNote ? confirming.preview.context.note_markdown : '',
    });
  const offered = confirming !== null && stillOffered(confirming, places);
  const sending = createRun.isPending;

  const back = () => {
    setConfirming(null);
    createRun.reset();
  };

  const changeOpen = (next: boolean) => {
    if (sending) return;
    setOpen(next);
    if (!next) {
      back();
      loadContext.reset();
    }
  };

  const send = () => {
    if (!spec || !confirming || !offered || sending) return;
    createRun.mutate(
      {
        worker_id: confirming.place.worker.id,
        workspace: confirming.place.workspace.key,
        repo: confirming.repo,
        task_id: taskId,
        ...budgetBody(budget),
        spec,
      },
      {
        onSuccess: (run) => {
          setOpen(false);
          setConfirming(null);
          setDraft(EMPTY_SPEC_DRAFT);
          setBudget(undefined);
          setWithNote(true);
          onRequested?.(run);
        },
      }
    );
  };

  const renderPlace = (current: Place) => (
    <div className="space-y-4">
      {places.length > 1 && (
        <div className="space-y-2">
          <Label>作業する場所</Label>
          <Select value={current.id} onValueChange={setPlaceId}>
            <SelectTrigger aria-label="作業する場所">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {places.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.worker.name} › {item.workspace.key}
                  {!item.worker.online && '（オフライン）'}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      {repos.length > 1 && (
        <div className="space-y-2">
          <Label>リポジトリ</Label>
          <Select value={repo ?? ''} onValueChange={setRepoName}>
            <SelectTrigger aria-label="リポジトリ">
              <SelectValue placeholder="選んでください" />
            </SelectTrigger>
            <SelectContent>
              {repos.map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
      <BudgetField value={budget} onChange={setBudget} limit={limit} fallback={limit} />
      {!current.worker.online && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {current.worker.name} は今オフラインです。依頼は残り、PC が戻ったときに始まります。
        </p>
      )}
      {current.worker.notice && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {current.worker.name} からのお知らせ: {current.worker.notice}
        </p>
      )}
    </div>
  );

  let body: ReactNode;
  if (spec && confirming) {
    body = (
      <>
        <dl className="grid gap-x-4 gap-y-1 rounded border p-3 text-sm sm:grid-cols-[8rem_1fr]">
          <dt className="text-muted-foreground">作業する場所</dt>
          <dd className="break-words">
            {confirming.place.worker.name} › {confirming.place.workspace.key} › {confirming.repo}
          </dd>
          <dt className="text-muted-foreground">費用の上限</dt>
          <dd>1回 {formatUsd(budget ?? confirming.place.workspace.max_cost_usd_per_turn)}</dd>
        </dl>
        <RunSpecView spec={spec} />
        {confirming.preview.context.note_markdown.trim() && (
          <div className="flex items-center gap-2">
            <Checkbox
              id={`with-note-${taskId}`}
              checked={withNote}
              disabled={sending}
              onCheckedChange={(value) => setWithNote(value === true)}
            />
            <Label htmlFor={`with-note-${taskId}`} className="font-normal">
              ノートを渡す
            </Label>
          </div>
        )}
        {confirming.preview.truncated && withNote && (
          <p className="text-sm text-amber-700 dark:text-amber-400">
            ノートが長いため、終わりの部分は渡りません。
          </p>
        )}
        {!offered && (
          <p role="alert" className="text-sm text-destructive">
            選んだ作業場所の設定が変わりました。戻って選び直してください。
          </p>
        )}
        <RunErrorText error={createRun.error} />
        <DialogFooter className="gap-2">
          <Button type="button" variant="outline" disabled={sending} onClick={back}>
            戻って直す
          </Button>
          <Button type="button" disabled={sending || !offered} onClick={send}>
            {sending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            この内容で依頼
          </Button>
        </DialogFooter>
      </>
    );
  } else if (workersQuery.isLoading) {
    body = (
      <div className="flex justify-center py-8">
        <Loader2
          role="status"
          aria-label="読み込み中"
          className="h-6 w-6 animate-spin text-muted-foreground"
        />
      </div>
    );
  } else if (workersQuery.isError) {
    body = <RunErrorText error={workersQuery.error} />;
  } else if (!place) {
    body = (
      <p className="text-sm">
        このプロジェクトで作業できる PC がまだありません。
        <Link href="/settings#agent-workers" className="text-primary underline underline-offset-2">
          設定の「実行ワーカー」
        </Link>
        に、つなぎ方があります。
      </p>
    );
  } else {
    body = (
      <>
        <SpecFields draft={draft} onChange={setDraft} disabled={loadContext.isPending} />
        {renderPlace(place)}
        <RunErrorText error={loadContext.error} />
        <DialogFooter>
          <Button
            type="button"
            disabled={problem !== null || loadContext.isPending}
            title={problem ?? undefined}
            onClick={() => repo !== null && loadContext.mutate({ place, repo })}
          >
            {loadContext.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            渡す内容を確認
          </Button>
        </DialogFooter>
      </>
    );
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{spec ? '渡す内容の確認' : 'エージェントに依頼'}</DialogTitle>
          <DialogDescription>
            {spec
              ? 'エージェントに渡るのは、ここに出ている内容だけです。ノートの内容も読んでから依頼してください。'
              : 'あなたの PC で、このタスクの作業を任せます。元のフォルダは書き換えません。'}
          </DialogDescription>
        </DialogHeader>
        {body}
      </DialogContent>
    </Dialog>
  );
}
