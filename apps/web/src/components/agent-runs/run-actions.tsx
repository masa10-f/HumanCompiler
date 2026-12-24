// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useId, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import {
  useAcceptRun,
  useAgentWorkers,
  useResumeRun,
  useSendRunFeedback,
} from '@/hooks/use-agent-runs';
import { INSTRUCTIONS_MAX, NOTE_MARKDOWN_MAX } from '@/lib/agent-runs';
import type { AgentRunDetail } from '@/types/agent-run';
import { RunErrorText } from './error-text';
import { RunRepeatForm } from './run-repeat-form';
import { BudgetField, budgetBody, budgetProblem } from './spec-fields';

function FeedbackForm({
  run,
  text,
  onChange,
}: {
  run: AgentRunDetail;
  text: string;
  onChange: (text: string) => void;
}) {
  const id = useId();
  const feedback = useSendRunFeedback(run.id);
  return (
    <div className="space-y-3">
      <Label htmlFor={id}>直してほしいこと</Label>
      <Textarea
        id={id}
        value={text}
        maxLength={INSTRUCTIONS_MAX}
        rows={5}
        disabled={feedback.isPending}
        placeholder="例: 図の縦軸を対数にして、刻み幅 0.05 の点も足して"
        onChange={(event) => onChange(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">
        エージェントは、ここまでの作業を覚えたまま続けます。
      </p>
      <RunErrorText error={feedback.error} />
      <Button
        type="button"
        disabled={!text.trim() || feedback.isPending}
        // Not mutate's own onSuccess: the form is gone by then, and with it the
        // callback, and the text would be shown as unsent.
        onClick={() =>
          void feedback.mutateAsync(text.trim()).then(
            () => onChange(''),
            () => undefined
          )
        }
      >
        {feedback.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
        フィードバックを送る
      </Button>
    </div>
  );
}

function AcceptForm({ run }: { run: AgentRunDetail }) {
  const id = useId();
  const accept = useAcceptRun(run.id);
  const [note, setNote] = useState(run.note_draft ?? '');
  const [writeNote, setWriteNote] = useState(true);
  const [completeTask, setCompleteTask] = useState(false);
  const target = run.task_id ? 'タスク' : 'プロジェクト';
  const pending = accept.isPending;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <Checkbox
          id={`${id}-write`}
          checked={writeNote}
          disabled={pending}
          onCheckedChange={(value) => setWriteNote(value === true)}
        />
        <Label htmlFor={`${id}-write`} className="font-normal">
          結果を{target}のログのノートに書く
        </Label>
      </div>
      {writeNote && (
        <div className="space-y-2">
          <Label htmlFor={`${id}-note`}>ノートに書く文（Markdown）</Label>
          <Textarea
            id={`${id}-note`}
            value={note}
            maxLength={NOTE_MARKDOWN_MAX}
            rows={12}
            className="font-mono text-xs"
            disabled={pending}
            onChange={(event) => setNote(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            <code>![…](attachment:…)</code> の行が図です。消すと、その図は載りません。
          </p>
        </div>
      )}
      {run.task_id && (
        <div className="flex items-center gap-2">
          <Checkbox
            id={`${id}-task`}
            checked={completeTask}
            disabled={pending}
            onCheckedChange={(value) => setCompleteTask(value === true)}
          />
          <Label htmlFor={`${id}-task`} className="font-normal">
            タスクも完了にする
          </Label>
        </div>
      )}
      <RunErrorText error={accept.error} />
      <Button
        type="button"
        disabled={pending}
        onClick={() =>
          accept.mutate({
            ...(writeNote && note.trim() && { note_markdown: note }),
            ...(completeTask && { complete_task: true }),
          })
        }
      >
        {pending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
        完了にする
      </Button>
    </div>
  );
}

function ResumeForm({
  run,
  text,
  onChange,
}: {
  run: AgentRunDetail;
  text: string;
  onChange: (text: string) => void;
}) {
  const id = useId();
  const resume = useResumeRun(run.id);
  const workers = useAgentWorkers();
  const [budget, setBudget] = useState<number | undefined>(undefined);
  const limit =
    workers.data
      ?.find((worker) => worker.id === run.worker_id)
      ?.workspaces.find((workspace) => workspace.key === run.workspace)
      ?.max_cost_usd_per_turn ?? null;
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor={id}>伝えること（任意）</Label>
        <Textarea
          id={id}
          value={text}
          maxLength={INSTRUCTIONS_MAX}
          rows={3}
          disabled={resume.isPending}
          onChange={(event) => onChange(event.target.value)}
        />
      </div>
      <BudgetField
        value={budget}
        onChange={setBudget}
        limit={limit}
        fallback={run.max_cost_usd}
        disabled={resume.isPending}
      />
      <RunErrorText error={resume.error} />
      <Button
        type="button"
        disabled={resume.isPending || budgetProblem(budget, limit) !== null}
        onClick={() =>
          void resume
            .mutateAsync({
              ...(text.trim() && { message: text.trim() }),
              ...budgetBody(budget),
            })
            .then(
              () => onChange(''),
              () => undefined
            )
        }
      >
        {resume.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
        続きから再開
      </Button>
    </div>
  );
}

/** Written text whose form went away because the run had moved on elsewhere. */
function UnsentText({ text, onDiscard }: { text: string; onDiscard: () => void }) {
  return (
    <div className="space-y-2 rounded-lg border border-amber-400/50 p-3">
      <p className="text-sm">
        実行の状態が変わっていたため、次の文は送られていません。必要なら写してください。
      </p>
      <Textarea aria-label="送られなかった文" readOnly rows={4} value={text} />
      <Button type="button" variant="outline" size="sm" onClick={onDiscard}>
        消す
      </Button>
    </div>
  );
}

/** What the user can do with the run now: the actions its state allows. */
export function RunActions({ run }: { run: AgentRunDetail }) {
  // Above the forms, so a failure or a change of state never drops the text.
  const [text, setText] = useState('');
  const [repeating, setRepeating] = useState(false);
  const turn = run.turns.at(-1)?.id;

  if (run.status === 'review') {
    const keep = 'mt-4 data-[state=inactive]:hidden';
    return (
      <Tabs defaultValue="feedback">
        <TabsList className="h-auto flex-wrap">
          <TabsTrigger value="feedback">フィードバック</TabsTrigger>
          <TabsTrigger value="repeat">追試する</TabsTrigger>
          <TabsTrigger value="accept">完了にする</TabsTrigger>
        </TabsList>
        {/* Kept mounted: looking at another tab does not drop what was written. */}
        <TabsContent value="feedback" forceMount className={keep}>
          <FeedbackForm run={run} text={text} onChange={setText} />
        </TabsContent>
        <TabsContent value="repeat" forceMount className={keep}>
          <RunRepeatForm run={run} />
        </TabsContent>
        <TabsContent value="accept" forceMount className={keep}>
          {/* A new result comes with a new draft. */}
          <AcceptForm key={turn} run={run} />
        </TabsContent>
      </Tabs>
    );
  }

  const canResume = run.status === 'failed' || run.status === 'interrupted';
  const ended = canResume || run.status === 'done' || run.status === 'cancelled';
  return (
    <div className="space-y-4">
      {text && !canResume && <UnsentText text={text} onDiscard={() => setText('')} />}
      {canResume && <ResumeForm run={run} text={text} onChange={setText} />}
      {ended &&
        run.base_commit &&
        (repeating ? (
          <RunRepeatForm run={run} />
        ) : (
          <Button type="button" variant="outline" onClick={() => setRepeating(true)}>
            追試する
          </Button>
        ))}
    </div>
  );
}
