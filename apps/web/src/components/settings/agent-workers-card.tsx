// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { Monitor } from 'lucide-react';
import { RunErrorText } from '@/components/agent-runs/error-text';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useAgentWorkers } from '@/hooks/use-agent-runs';
import { useProjectOptions } from '@/hooks/use-project-query';
import { formatRunTime, formatUsd } from '@/lib/agent-runs';
import { getApiEndpoint, getFallbackApiEndpoint } from '@/lib/config';
import type { AgentWorker } from '@/types/agent-run';

function WorkerStatus({ worker }: { worker: AgentWorker }) {
  if (!worker.connected) return <Badge variant="secondary">トークン失効</Badge>;
  return worker.online ? (
    <Badge variant="success">オンライン</Badge>
  ) : (
    <Badge variant="outline">オフライン</Badge>
  );
}

function WorkerRow({
  worker,
  projectTitle,
}: {
  worker: AgentWorker;
  projectTitle: (id: string) => string;
}) {
  return (
    <li className="space-y-2 rounded border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="min-w-0 break-words font-medium">{worker.name}</h3>
        <WorkerStatus worker={worker} />
      </div>
      <p className="text-xs text-muted-foreground">
        版 {worker.version}
        {worker.last_seen_at && ` ・ 最後の連絡 ${formatRunTime(worker.last_seen_at)}`}
      </p>
      {worker.notice && (
        <p className="break-words text-sm text-amber-700 dark:text-amber-400">
          {worker.notice}
        </p>
      )}
      {worker.workspaces.length === 0 ? (
        <p className="text-sm text-muted-foreground">作業できるフォルダがありません。</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {worker.workspaces.map((workspace) => (
            <li key={workspace.key} className="break-words">
              <span className="font-medium">{workspace.key}</span>
              <span className="text-muted-foreground">
                {` ・ ${projectTitle(workspace.project_id)} ・ リポジトリ ${workspace.repos.join('、')}`}
                {` ・ 1回 ${formatUsd(workspace.max_cost_usd_per_turn)}、${workspace.max_minutes_per_turn}分まで`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Step({ title, children }: { title: string; children: ReactNode }) {
  return (
    <li className="space-y-1">
      <span className="font-medium">{title}</span>
      <div className="text-muted-foreground">{children}</div>
    </li>
  );
}

function SetupGuide() {
  const [apiUrl, setApiUrl] = useState('');
  useEffect(() => {
    // Known only in the browser, where the page may be served from another host.
    setApiUrl(getApiEndpoint() || getFallbackApiEndpoint() || window.location.origin);
  }, []);
  return (
    <details className="rounded border p-3 text-sm">
      <summary className="cursor-pointer font-medium">つなぎ方</summary>
      <ol className="mt-3 list-decimal space-y-3 pl-5">
        <Step title="API の費用に上限を付ける">
          Claude Console でワーカー専用のワークスペースと API
          キーを作り、支出の上限を設定します。自動の追加購入（auto-reload）は切っておきます。確実な上限になるのは、この設定だけです。
        </Step>
        <Step title="ワーカー用のトークンを作る">
          上の「エージェントトークン」で、プリセット「ワーカー」を選んで作ります。スコープは{' '}
          <code>runs:execute</code> だけです。このトークンでは、ノートやタスクは読めません。
        </Step>
        <Step title="PC にワーカーを設定する">
          トークンと API
          キーを、自分だけが読めるファイルに置きます。作業してよいフォルダごとに、HumanCompiler
          のプロジェクト、リポジトリ、1回の費用と時間の上限を書きます。接続先は{' '}
          <code className="break-all">{apiUrl}</code> です。
        </Step>
        <Step title="ワーカーを起動する">
          つながると、この一覧に「オンライン」と出ます。タスクの「エージェントに依頼」が使えるようになります。
        </Step>
      </ol>
    </details>
  );
}

/** The programs on the user's PCs that carry out agent runs, and how to add one. */
export function AgentWorkersCard() {
  const { data: workers, isLoading, error } = useAgentWorkers();
  const { data: projects } = useProjectOptions();
  const projectTitle = (id: string) =>
    projects?.find((project) => project.id === id)?.title ?? '（不明なプロジェクト）';

  return (
    <Card id="agent-workers" className="scroll-mt-20">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Monitor className="h-5 w-5" />
          実行ワーカー
        </CardTitle>
        <CardDescription>
          あなたの PC で動き、HumanCompiler からの依頼をエージェントに実行させるプログラム
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading ? (
          <p className="text-sm text-muted-foreground">読み込み中...</p>
        ) : error ? (
          <RunErrorText error={error} />
        ) : workers?.length ? (
          <ul className="space-y-2">
            {workers.map((worker) => (
              <WorkerRow key={worker.id} worker={worker} projectTitle={projectTitle} />
            ))}
          </ul>
        ) : (
          <p className="rounded border border-dashed p-4 text-sm text-muted-foreground">
            つながっている PC はありません
          </p>
        )}
        <SetupGuide />
      </CardContent>
    </Card>
  );
}
