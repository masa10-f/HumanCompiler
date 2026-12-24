// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import type { ReactNode } from 'react';
import { ImageOff } from 'lucide-react';
import { AttachmentImage } from '@/components/notes/attachment-image';
import { Badge, type BadgeProps } from '@/components/ui/badge';
import { VERDICT_LABELS } from '@/lib/agent-runs';
import type {
  AgentRunFigure,
  AgentRunMetric,
  AgentRunResult,
  AgentRunVerdict,
} from '@/types/agent-run';
import { RunMarkdown } from './run-markdown';

const VERDICT_VARIANTS: Record<AgentRunVerdict, BadgeProps['variant']> = {
  supports: 'success',
  refutes: 'destructive',
  inconclusive: 'warning',
  not_applicable: 'outline',
};

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Lines({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm">
      {items.map((item, index) => (
        <li key={index} className="whitespace-pre-wrap break-words">
          {item}
        </li>
      ))}
    </ul>
  );
}

/** Fifteen digits hold any decimal as written, without `4.010000000000001`. */
function metricText(value: number | string): string {
  return typeof value === 'number' ? String(Number(value.toPrecision(15))) : value;
}

export function MetricValue({ metric }: { metric: AgentRunMetric }) {
  const hasUncertainty =
    metric.uncertainty !== null &&
    metric.uncertainty !== undefined &&
    metric.uncertainty !== '';
  return (
    <span className="tabular-nums">
      {metricText(metric.value)}
      {hasUncertainty && ` ± ${metricText(metric.uncertainty!)}`}
      {metric.unit && ` ${metric.unit}`}
    </span>
  );
}

function Metrics({ metrics }: { metrics: AgentRunMetric[] }) {
  const hasCondition = metrics.some((metric) => metric.condition);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            <th className="py-1.5 pr-4 font-medium">指標</th>
            <th className="py-1.5 pr-4 font-medium">値</th>
            {hasCondition && <th className="py-1.5 font-medium">条件</th>}
          </tr>
        </thead>
        <tbody>
          {metrics.map((metric, index) => (
            <tr key={index} className="border-b align-top last:border-0">
              <td className="break-words py-1.5 pr-4">{metric.name}</td>
              <td className="whitespace-nowrap py-1.5 pr-4">
                <MetricValue metric={metric} />
              </td>
              {hasCondition && (
                <td className="break-words py-1.5 text-muted-foreground">
                  {metric.condition}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Figure({ figure }: { figure: AgentRunFigure }) {
  return (
    <figure className="min-w-0 space-y-1">
      {figure.attachment_id ? (
        <AttachmentImage attachmentId={figure.attachment_id} caption={figure.caption} />
      ) : (
        <div className="flex items-center gap-2 rounded-md border border-dashed p-3 text-sm text-muted-foreground">
          <ImageOff className="h-4 w-4 shrink-0" />
          図を受け取れませんでした。ファイルは PC にあります。
        </div>
      )}
      <figcaption className="break-words text-sm text-muted-foreground">
        {figure.caption}
        <span className="block break-all font-mono text-xs">{figure.path}</span>
      </figcaption>
    </figure>
  );
}

/** What the agent says it found. What the worker measured is shown apart. */
export function RunResultView({ result }: { result: AgentRunResult }) {
  const verdict = VERDICT_LABELS[result.verdict];
  return (
    <div className="space-y-5">
      {verdict && (
        <div className="flex flex-wrap items-start gap-2 text-sm">
          <Badge variant={VERDICT_VARIANTS[result.verdict]}>{verdict}</Badge>
          <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">
            {result.verdict_reason}
          </span>
        </div>
      )}
      <RunMarkdown>{result.summary}</RunMarkdown>
      {result.metrics.length > 0 && (
        <Part title="数値">
          <Metrics metrics={result.metrics} />
        </Part>
      )}
      {result.figures.length > 0 && (
        <Part title="図">
          <div className="grid gap-4 sm:grid-cols-2">
            {result.figures.map((figure, index) => (
              <Figure key={index} figure={figure} />
            ))}
          </div>
        </Part>
      )}
      {result.caveats.length > 0 && (
        <Part title="確かめていないこと">
          <Lines items={result.caveats} />
        </Part>
      )}
      {result.next_steps.length > 0 && (
        <Part title="次に試すとよいこと">
          <Lines items={result.next_steps} />
        </Part>
      )}
      {result.reproduce.length > 0 && (
        <Part title="再現の手順">
          <pre className="overflow-x-auto rounded bg-muted p-3 text-xs">
            <code>{result.reproduce.join('\n')}</code>
          </pre>
        </Part>
      )}
      {result.artifacts.length > 0 && (
        <Part title="PC に残したファイル">
          <ul className="space-y-1 text-sm">
            {result.artifacts.map((artifact, index) => (
              <li key={index} className="break-words">
                <code className="break-all text-xs">{artifact.path}</code>
                {artifact.description && (
                  <span className="text-muted-foreground"> — {artifact.description}</span>
                )}
              </li>
            ))}
          </ul>
        </Part>
      )}
    </div>
  );
}
