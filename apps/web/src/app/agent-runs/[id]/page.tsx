// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { ArrowLeft, Loader2 } from 'lucide-react';
import { RunErrorText } from '@/components/agent-runs/error-text';
import { RunDetailView } from '@/components/agent-runs/run-detail-view';
import { AppHeader } from '@/components/layout/app-header';
import { Button } from '@/components/ui/button';
import { useAgentRun } from '@/hooks/use-agent-runs';
import { useAuth } from '@/hooks/use-auth';
import { agentRunPath } from '@/lib/agent-runs';
import { loginPath } from '@/lib/login-redirect';

export default function AgentRunPage() {
  const runId = useParams().id as string;
  const router = useRouter();
  const { loading, isAuthenticated } = useAuth();
  const ready = !loading && isAuthenticated;
  const { data: run, error, refetch } = useAgentRun(runId, { enabled: ready });

  useEffect(() => {
    // The log notes link to this page: come back to it after login.
    if (!loading && !isAuthenticated) router.replace(loginPath(agentRunPath(runId)));
  }, [loading, isAuthenticated, router, runId]);

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900">
      <AppHeader currentPage="agent-runs" />
      <main className="mx-auto max-w-4xl space-y-4 px-4 py-6 sm:px-6">
        <Button variant="outline" size="sm" asChild>
          <Link href="/agent-runs">
            <ArrowLeft className="mr-2 h-4 w-4" />
            エージェントの実行
          </Link>
        </Button>
        {run ? (
          <>
            {/* The last state stays readable while a refresh fails. */}
            <RunErrorText error={error} />
            <RunDetailView key={run.id} run={run} />
          </>
        ) : error ? (
          <div className="space-y-3">
            <RunErrorText error={error} />
            <Button variant="outline" size="sm" onClick={() => void refetch()}>
              再試行
            </Button>
          </div>
        ) : (
          <div className="flex justify-center py-12">
            <Loader2
              role="status"
              aria-label="読み込み中"
              className="h-6 w-6 animate-spin text-muted-foreground"
            />
          </div>
        )}
      </main>
    </div>
  );
}
