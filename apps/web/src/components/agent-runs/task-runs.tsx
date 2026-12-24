// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { Bot } from 'lucide-react';
import { useAgentRuns } from '@/hooks/use-agent-runs';
import { RunErrorText } from './error-text';
import { RunListItem } from './run-list-item';

const SHOWN = 20;

/** The agent runs of a task; nothing until there is one. */
export function TaskRuns({ taskId }: { taskId: string }) {
  const { data, error } = useAgentRuns({ task_id: taskId, limit: SHOWN });
  if (!error && !data?.items.length) return null;
  return (
    <section aria-label="エージェントの実行">
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
        <Bot className="h-4 w-4" />
        エージェントの実行
      </h3>
      <RunErrorText error={error} />
      <ul className="space-y-2">
        {data?.items.map((run) => (
          <li key={run.id}>
            <RunListItem run={run} showTask={false} />
          </li>
        ))}
      </ul>
      {data && data.total > data.items.length && (
        <p className="mt-2 text-xs text-muted-foreground">
          ほかに {data.total - data.items.length} 件あります。
        </p>
      )}
    </section>
  );
}
