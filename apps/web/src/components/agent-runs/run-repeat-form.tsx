// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useId, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { useAgentWorkers, useCreateAgentRun } from '@/hooks/use-agent-runs';
import {
  agentRunPath,
  draftToSpec,
  INSTRUCTIONS_MAX,
  latestResult,
  specDraftProblem,
  specToDraft,
} from '@/lib/agent-runs';
import type { AgentRunDetail, AgentRunRelation } from '@/types/agent-run';
import { RunErrorText } from './error-text';
import { RunSpecView } from './run-spec-view';
import { BudgetField, budgetBody, budgetProblem, SpecFields } from './spec-fields';

type StartFrom = 'base' | 'head';

interface Choice<T extends string> {
  value: T;
  label: string;
  description: string;
  disabled?: boolean;
}

function Choices<T extends string>({
  legend,
  value,
  onChange,
  choices,
  disabled,
}: {
  legend: string;
  value: T;
  onChange: (value: T) => void;
  choices: Choice<T>[];
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">{legend}</p>
      <RadioGroup
        value={value}
        onValueChange={(next) => onChange(next as T)}
        aria-label={legend}
        disabled={disabled}
      >
        {choices.map((choice) => (
          <div key={choice.value} className="flex items-start gap-2">
            <RadioGroupItem
              value={choice.value}
              id={`${id}-${choice.value}`}
              className="mt-1"
              disabled={disabled || choice.disabled}
            />
            <Label htmlFor={`${id}-${choice.value}`} className="space-y-0.5 font-normal">
              <span className="block font-medium">{choice.label}</span>
              <span className="block text-xs text-muted-foreground">
                {choice.description}
              </span>
            </Label>
          </div>
        ))}
      </RadioGroup>
    </div>
  );
}

/**
 * Repeats a run as a new one that remembers nothing of it: under the same
 * conditions, to see whether the result holds, or under changed ones.
 */
export function RunRepeatForm({ run }: { run: AgentRunDetail }) {
  const id = useId();
  const router = useRouter();
  const createRun = useCreateAgentRun();
  const workers = useAgentWorkers();

  const [relation, setRelation] = useState<AgentRunRelation>('replication');
  const [message, setMessage] = useState('');
  const [draft, setDraft] = useState(() => specToDraft(run.spec));
  const [chosenStart, setChosenStart] = useState<StartFrom | null>(null);
  const [shareResult, setShareResult] = useState(false);
  const [budget, setBudget] = useState<number | undefined>(undefined);

  if (!run.base_commit) {
    return (
      <p className="text-sm text-muted-foreground">
        出発点のコミットが記録されていないため、この実行は追試できません。
      </p>
    );
  }

  const replication = relation === 'replication';
  // Each kind has its own natural start: writing the code again tests the
  // result, going on from it changes one thing.
  const preferred = chosenStart ?? (replication ? 'base' : 'head');
  const startFrom: StartFrom = run.head_commit ? preferred : 'base';
  const limit =
    workers.data
      ?.find((worker) => worker.id === run.worker_id)
      ?.workspaces.find((workspace) => workspace.key === run.workspace)
      ?.max_cost_usd_per_turn ?? null;
  const nextSteps = latestResult(run)?.result.next_steps ?? [];
  const problem =
    (replication ? null : specDraftProblem(draft)) ?? budgetProblem(budget, limit);
  const sending = createRun.isPending;

  const addNextStep = (step: string) =>
    setDraft((current) => ({
      ...current,
      instructions: `${current.instructions.trimEnd()}\n\n今回変えるところ: ${step}`,
    }));

  const send = () => {
    if (problem || sending) return;
    const common = {
      parent_run_id: run.id,
      start_from: startFrom,
      ...budgetBody(budget),
    };
    createRun.mutate(
      replication
        ? {
            ...common,
            relation: 'replication',
            ...(message.trim() && { message: message.trim() }),
          }
        : {
            ...common,
            relation: 'variation',
            spec: draftToSpec(draft, run.spec.context),
            share_parent_result: shareResult,
          },
      { onSuccess: (created) => router.push(agentRunPath(created.id)) }
    );
  };

  return (
    <div className="space-y-5">
      <Choices
        legend="追試の種類"
        value={relation}
        onChange={setRelation}
        disabled={sending}
        choices={[
          {
            value: 'replication',
            label: '同じ条件',
            description:
              '結果が偶然や実装の誤りでないかを確かめます。前回の結論は見せません。',
          },
          {
            value: 'variation',
            label: '条件を変える',
            description: '前回の依頼を写し、変えたいところだけを直します。',
          },
        ]}
      />

      {replication ? (
        <>
          <div className="space-y-2">
            <Label htmlFor={`${id}-message`}>追加の指示（任意）</Label>
            <Textarea
              id={`${id}-message`}
              value={message}
              maxLength={INSTRUCTIONS_MAX}
              rows={3}
              disabled={sending}
              placeholder="前回の結論は書かないでください"
              onChange={(event) => setMessage(event.target.value)}
            />
          </div>
          <details className="rounded border p-3">
            <summary className="cursor-pointer text-sm font-medium">
              渡す依頼（前回と同じ）
            </summary>
            <div className="mt-3">
              <RunSpecView spec={run.spec} />
            </div>
          </details>
        </>
      ) : (
        <>
          {nextSteps.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-medium">「次に試すとよいこと」を指示に足す</p>
              <ul className="space-y-1">
                {nextSteps.map((step, index) => (
                  <li key={index}>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-auto whitespace-normal break-words py-1.5 text-left font-normal"
                      disabled={sending}
                      onClick={() => addNextStep(step)}
                    >
                      {step}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <SpecFields draft={draft} onChange={setDraft} disabled={sending} />
          <details className="rounded border p-3">
            <summary className="cursor-pointer text-sm font-medium">
              渡す資料（前回と同じ）
            </summary>
            <div className="mt-3">
              <RunSpecView spec={draftToSpec(draft, run.spec.context)} />
            </div>
          </details>
          <div className="flex items-start gap-2">
            <Checkbox
              id={`${id}-share`}
              className="mt-0.5"
              checked={shareResult}
              disabled={sending}
              onCheckedChange={(value) => setShareResult(value === true)}
            />
            <Label htmlFor={`${id}-share`} className="font-normal">
              前回の結果を見せる
              <span className="block text-xs text-muted-foreground">
                見せると、前回の結論に引きずられることがあります。
              </span>
            </Label>
          </div>
        </>
      )}

      <Choices
        legend="コードの出発点"
        value={startFrom}
        onChange={setChosenStart}
        disabled={sending}
        choices={[
          {
            value: 'base',
            label: '実装からやり直す',
            description: '前回が始めたときのコードから始めます。',
          },
          {
            value: 'head',
            label: replication ? '同じコードで動かし直す' : '前回のコードの続きから',
            description: run.head_commit
              ? '前回が終わったときのコードから始めます。'
              : '前回の終わりのコミットが無いため選べません。',
            disabled: !run.head_commit,
          },
        ]}
      />
      <BudgetField
        value={budget}
        onChange={setBudget}
        limit={limit}
        fallback={limit === null ? run.max_cost_usd : Math.min(run.max_cost_usd, limit)}
        disabled={sending}
      />
      {problem && !replication && (
        <p className="text-sm text-muted-foreground">{problem}</p>
      )}
      <RunErrorText error={createRun.error} />
      <Button type="button" disabled={problem !== null || sending} onClick={send}>
        {sending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
        追試を依頼
      </Button>
    </div>
  );
}
