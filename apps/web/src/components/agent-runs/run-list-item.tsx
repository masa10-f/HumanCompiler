// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import Link from 'next/link';
import { Badge } from '@/components/ui/badge';
import { agentRunPath, formatRunTime, formatUsd, RELATION_LABELS } from '@/lib/agent-runs';
import type { AgentRunSummary } from '@/types/agent-run';
import { RunStatusBadge } from './run-status-badge';

/** A run in a list. On a task's own page the task goes without saying,
 *  and what was asked tells the runs apart. */
export function RunListItem({
  run,
  showTask = true,
}: {
  run: AgentRunSummary;
  showTask?: boolean;
}) {
  const place = showTask
    ? [run.project_title, run.task_title !== run.title ? run.task_title : null]
        .filter(Boolean)
        .join(' › ')
    : '';
  const heading = showTask ? run.title : run.excerpt || run.title;
  return (
    <Link
      href={agentRunPath(run.id)}
      className="block rounded-lg border bg-card p-3 transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="line-clamp-2 min-w-0 break-words text-sm font-medium">
          {heading}
        </span>
        <RunStatusBadge status={run.status} className="shrink-0" />
      </div>
      {run.excerpt && run.excerpt !== heading && (
        <p className="mt-0.5 truncate text-sm text-muted-foreground">{run.excerpt}</p>
      )}
      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        {place && <span className="min-w-0 break-words">{place}</span>}
        {run.relation && <Badge variant="outline">{RELATION_LABELS[run.relation]}</Badge>}
        <span>{formatRunTime(run.updated_at)}</span>
        <span>{formatUsd(run.total_cost_usd)}</span>
        {run.cancel_requested && <span>中止を依頼済み</span>}
      </div>
    </Link>
  );
}
