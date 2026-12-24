// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useId, useState } from 'react';
import { Plus, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { NumberInput } from '@/components/ui/number-input';
import { Textarea } from '@/components/ui/textarea';
import {
  formatUsd,
  INSTRUCTIONS_MAX,
  PARAMETER_NAME_MAX,
  PARAMETER_VALUE_MAX,
  PARAMETERS_MAX,
  SPEC_TEXT_MAX,
  type SpecDraft,
} from '@/lib/agent-runs';

const EXPERIMENT_FIELDS = [
  { name: 'question', label: '問い', placeholder: '例: 刻み幅を半分にすると、誤差は1/4になるか' },
  { name: 'method', label: '方法', placeholder: '例: 同じ初期値で、刻み幅だけを変えて比べる' },
  { name: 'supports_if', label: '支持とする条件', placeholder: '例: 誤差の比が 3.5〜4.5' },
  { name: 'refutes_if', label: '否定とする条件', placeholder: '例: 誤差の比が 2 以下' },
] as const;

interface SpecFieldsProps {
  draft: SpecDraft;
  onChange: (draft: SpecDraft) => void;
  disabled?: boolean;
}

/** The instructions and, folded until used, what makes the request an experiment. */
export function SpecFields({ draft, onChange, disabled }: SpecFieldsProps) {
  const id = useId();
  const set = (change: Partial<SpecDraft>) => onChange({ ...draft, ...change });
  const [experimentOpen, setExperimentOpen] = useState(
    () =>
      EXPERIMENT_FIELDS.some(({ name }) => draft[name].trim()) ||
      draft.parameters.length > 0
  );

  const setParameter = (index: number, change: { name?: string; value?: string }) =>
    set({
      parameters: draft.parameters.map((item, position) =>
        position === index ? { ...item, ...change } : item
      ),
    });

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <Label htmlFor={`${id}-instructions`}>指示</Label>
        <Textarea
          id={`${id}-instructions`}
          value={draft.instructions}
          maxLength={INSTRUCTIONS_MAX}
          rows={6}
          disabled={disabled}
          placeholder="やってほしいことと、何が分かれば終わりかを書く"
          onChange={(event) => set({ instructions: event.target.value })}
        />
      </div>

      <details
        className="rounded border p-3"
        open={experimentOpen}
        onToggle={(event) => setExperimentOpen(event.currentTarget.open)}
      >
        <summary className="cursor-pointer text-sm font-medium">実験として依頼</summary>
        <div className="mt-3 space-y-4">
          {EXPERIMENT_FIELDS.map(({ name, label, placeholder }) => (
            <div key={name} className="space-y-2">
              <Label htmlFor={`${id}-${name}`}>{label}</Label>
              <Textarea
                id={`${id}-${name}`}
                value={draft[name]}
                maxLength={SPEC_TEXT_MAX}
                rows={2}
                disabled={disabled}
                placeholder={placeholder}
                onChange={(event) => set({ [name]: event.target.value })}
              />
            </div>
          ))}
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">パラメータ</legend>
            {draft.parameters.map((parameter, index) => (
              <div key={index} className="flex items-center gap-2">
                <Input
                  aria-label={`パラメータ${index + 1}の名前`}
                  placeholder="名前"
                  value={parameter.name}
                  maxLength={PARAMETER_NAME_MAX}
                  disabled={disabled}
                  onChange={(event) => setParameter(index, { name: event.target.value })}
                />
                <Input
                  aria-label={`パラメータ${index + 1}の値`}
                  placeholder="値"
                  value={parameter.value}
                  maxLength={PARAMETER_VALUE_MAX}
                  disabled={disabled}
                  onChange={(event) => setParameter(index, { value: event.target.value })}
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="shrink-0"
                  disabled={disabled}
                  aria-label={`パラメータ${index + 1}を消す`}
                  onClick={() =>
                    set({ parameters: draft.parameters.filter((_, i) => i !== index) })
                  }
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            ))}
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={disabled || draft.parameters.length >= PARAMETERS_MAX}
              onClick={() =>
                set({ parameters: [...draft.parameters, { name: '', value: '' }] })
              }
            >
              <Plus className="mr-2 h-4 w-4" />
              パラメータを足す
            </Button>
          </fieldset>
        </div>
      </details>
    </div>
  );
}

/** The cost limit of one turn, to the cent. Why it cannot be sent, or null. */
export function budgetProblem(value: number | undefined, limit: number | null): string | null {
  if (value === undefined) return null;
  if (value < 0.01) return '費用の上限は $0.01 以上にしてください。';
  if (limit !== null && value > limit) {
    return `費用の上限は ${formatUsd(limit)} までにしてください。`;
  }
  return null;
}

/** The amount as the API takes it: two decimals, or left out for the default. */
export function budgetBody(value: number | undefined): { max_cost_usd?: number } {
  return value === undefined ? {} : { max_cost_usd: Math.round(value * 100) / 100 };
}

export function BudgetField({
  value,
  onChange,
  limit,
  fallback,
  disabled,
}: {
  value: number | undefined;
  onChange: (value: number | undefined) => void;
  /** The most the workspace allows, or null while it is not known. */
  limit: number | null;
  /** What applies when the field is left empty. */
  fallback: number | null;
  disabled?: boolean;
}) {
  const id = useId();
  const problem = budgetProblem(value, limit);
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>1回の費用の上限（ドル）</Label>
      <NumberInput
        id={id}
        className="w-40"
        inputMode="decimal"
        min={0.01}
        max={limit ?? undefined}
        step="any"
        allowEmpty
        value={value}
        placeholder={fallback === null ? '' : String(fallback)}
        disabled={disabled}
        aria-invalid={problem !== null}
        onValueChange={onChange}
      />
      <p className={problem ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}>
        {problem ??
          `${limit === null ? '' : `最大 ${formatUsd(limit)}。`}届くと止まり、続きから再開できます。`}
      </p>
    </div>
  );
}
