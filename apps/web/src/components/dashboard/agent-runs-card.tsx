// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import Link from 'next/link';
import { Bot } from 'lucide-react';
import { RunStatusBadge } from '@/components/agent-runs/run-status-badge';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useAgentRunSummary } from '@/hooks/use-agent-runs';
import { agentRunPath } from '@/lib/agent-runs';

/** The agent runs that wait for the user. A failed fetch leaves only the title and the link. */
export function AgentRunsCard() {
  const { data, isLoading } = useAgentRunSummary();
  const waiting = data?.waiting_count ?? 0;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <Bot className="h-5 w-5 text-primary" />
            エージェントの実行
            {waiting > 0 && <Badge variant="secondary">{waiting}</Badge>}
          </CardTitle>
          <Link href="/agent-runs" className="shrink-0 text-sm text-primary hover:underline">
            すべて見る
          </Link>
        </div>
      </CardHeader>
      <CardContent>
        {isLoading && (
          <div
            data-testid="agent-runs-card-skeleton"
            className="h-5 w-2/3 animate-pulse rounded bg-muted"
          />
        )}
        {data && waiting === 0 && (
          <p className="text-sm text-muted-foreground">確認を待っている実行はありません</p>
        )}
        {data && waiting > 0 && (
          <ul className="space-y-2">
            {data.latest.map((run) => (
              <li key={run.id}>
                <Link
                  href={agentRunPath(run.id)}
                  className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted/50"
                >
                  <RunStatusBadge status={run.status} className="shrink-0" />
                  <span className="min-w-0">
                    <span className="block break-words">{run.title}</span>
                    {run.excerpt && run.excerpt !== run.title && (
                      <span className="block truncate text-xs text-muted-foreground">
                        {run.excerpt}
                      </span>
                    )}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
