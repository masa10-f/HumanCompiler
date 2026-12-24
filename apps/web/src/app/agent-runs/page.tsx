// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { RunErrorText } from '@/components/agent-runs/error-text';
import { RunListItem } from '@/components/agent-runs/run-list-item';
import { WorkerNotices } from '@/components/agent-runs/worker-notices';
import { AppHeader } from '@/components/layout/app-header';
import { Button } from '@/components/ui/button';
import { useAgentRuns } from '@/hooks/use-agent-runs';
import { useAuth } from '@/hooks/use-auth';
import { ACTIVE_STATUSES, CLOSED_STATUSES, WAITING_STATUSES } from '@/lib/agent-runs';
import { loginPath } from '@/lib/login-redirect';
import type { AgentRunStatus } from '@/types/agent-run';

const PAGE_SIZE = 20;

function RunSection({
  title,
  statuses,
  empty,
}: {
  title: string;
  statuses: readonly AgentRunStatus[];
  empty: string;
}) {
  const [offset, setOffset] = useState(0);
  const { data, isLoading, isPlaceholderData, error } = useAgentRuns({
    status: statuses,
    limit: PAGE_SIZE,
    offset,
  });
  const total = data?.total ?? 0;
  // Runs move between the sections, so this page may have run dry.
  const stranded = !isPlaceholderData && offset > 0 && data?.items.length === 0;
  useEffect(() => {
    if (stranded) {
      setOffset(Math.max(0, Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE));
    }
  }, [stranded, total]);

  return (
    <section aria-label={title} className="space-y-3">
      <h2 className="flex items-baseline gap-2 text-lg font-semibold">
        {title}
        {data && (
          <span className="text-sm font-normal text-muted-foreground">{total}</span>
        )}
      </h2>
      {isLoading ? (
        <Loader2
          role="status"
          aria-label="読み込み中"
          className="h-5 w-5 animate-spin text-muted-foreground"
        />
      ) : error ? (
        <RunErrorText error={error} />
      ) : total === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="space-y-2">
          {data?.items.map((run) => (
            <li key={run.id}>
              <RunListItem run={run} />
            </li>
          ))}
        </ul>
      )}
      {total > PAGE_SIZE && (
        <div className="flex justify-end gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={offset === 0 || isPlaceholderData}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
          >
            前へ
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={offset + PAGE_SIZE >= total || isPlaceholderData}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            次へ
          </Button>
        </div>
      )}
    </section>
  );
}

/** The user's agent runs, those that wait for them first. */
export default function AgentRunsPage() {
  const { loading, isAuthenticated } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !isAuthenticated) router.replace(loginPath('/agent-runs'));
  }, [loading, isAuthenticated, router]);

  if (loading || !isAuthenticated) {
    return (
      <div role="status" className="flex min-h-screen items-center justify-center">
        読み込み中…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900">
      <AppHeader currentPage="agent-runs" />
      <main className="mx-auto max-w-4xl space-y-8 px-4 py-8 sm:px-6">
        <div className="space-y-2">
          <h1 className="text-2xl font-bold">エージェントの実行</h1>
          <p className="text-sm text-muted-foreground">
            依頼は、タスクの「エージェントに依頼」からできます。
          </p>
        </div>
        <WorkerNotices />
        <RunSection
          title="あなたの番"
          statuses={WAITING_STATUSES}
          empty="確認を待っている実行はありません"
        />
        <RunSection
          title="実行中"
          statuses={ACTIVE_STATUSES}
          empty="実行中のものはありません"
        />
        <RunSection
          title="終わったもの"
          statuses={CLOSED_STATUSES}
          empty="終わった実行はまだありません"
        />
      </main>
    </div>
  );
}
