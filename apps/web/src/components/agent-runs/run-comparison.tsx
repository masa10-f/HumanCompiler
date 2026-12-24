// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import Link from 'next/link';
import { Badge } from '@/components/ui/badge';
import { useAgentRun } from '@/hooks/use-agent-runs';
import {
  agentRunPath,
  latestResult,
  pairMetrics,
  RELATION_LABELS,
  VERDICT_LABELS,
} from '@/lib/agent-runs';
import type { AgentRunDetail, AgentRunMetric } from '@/types/agent-run';
import { RunErrorText } from './error-text';
import { MetricValue } from './run-result-view';

function Cell({ metric }: { metric: AgentRunMetric | null }) {
  return (
    <td className="py-1.5 pr-4">
      {metric ? (
        <>
          <span className="whitespace-nowrap">
            <MetricValue metric={metric} />
          </span>
          {metric.condition && (
            <span className="block text-xs text-muted-foreground">{metric.condition}</span>
          )}
        </>
      ) : (
        '—'
      )}
    </td>
  );
}

/** Four digits are enough to see whether two values agree. */
function signed(value: number): string {
  if (value === 0) return '0';
  const text = String(Number(value.toPrecision(4)));
  return value > 0 ? `+${text}` : text;
}

/** A repeat next to the run it repeats: their verdicts and numbers. */
export function RunComparison({ run }: { run: AgentRunDetail }) {
  const parentId = run.parent_run_id;
  const parentQuery = useAgentRun(parentId ?? '', { enabled: parentId !== null });
  if (!parentId || !run.relation) return null;

  const parent = parentQuery.data;
  const own = latestResult(run)?.result;
  const other = parent && latestResult(parent)?.result;
  const pairs = own && other ? pairMetrics(other.metrics, own.metrics) : [];
  const verdict = (result: typeof own) =>
    (result && VERDICT_LABELS[result.verdict]) ?? '—';

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant="outline">{RELATION_LABELS[run.relation]}</Badge>
        <span className="text-muted-foreground">
          {run.parent_result_shared
            ? '前回の結果を見せて実行'
            : '前回の結果を見せずに実行'}
        </span>
        <Link
          href={agentRunPath(parentId)}
          className="text-primary underline underline-offset-2"
        >
          元の実行を開く
        </Link>
      </div>
      <RunErrorText error={parentQuery.error} />
      {parent && !other && (
        <p className="text-sm text-muted-foreground">元の実行には結果がありません。</p>
      )}
      {own && other && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-muted-foreground">
                <th className="py-1.5 pr-4 font-medium">指標</th>
                <th className="py-1.5 pr-4 font-medium">元の実行</th>
                <th className="py-1.5 pr-4 font-medium">この実行</th>
                <th className="py-1.5 font-medium">差</th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-b align-top">
                <td className="py-1.5 pr-4">判定</td>
                <td className="py-1.5 pr-4">{verdict(other)}</td>
                <td className="py-1.5 pr-4">{verdict(own)}</td>
                <td className="py-1.5">
                  {other.verdict === own.verdict ? '同じ' : '異なる'}
                </td>
              </tr>
              {pairs.map((pair, index) => (
                <tr key={index} className="border-b align-top last:border-0">
                  <td className="break-words py-1.5 pr-4">{pair.name}</td>
                  <Cell metric={pair.parent} />
                  <Cell metric={pair.child} />
                  <td className="whitespace-nowrap py-1.5 tabular-nums">
                    {pair.difference === null ? '—' : signed(pair.difference)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
