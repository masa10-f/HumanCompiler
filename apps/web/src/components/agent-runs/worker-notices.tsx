// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { AlertTriangle } from 'lucide-react';
import { useAgentWorkers } from '@/hooks/use-agent-runs';
import { formatRunTime } from '@/lib/agent-runs';

/** The workers that take no runs now, and why. A revoked one is not expected back. */
export function WorkerNotices() {
  const { data } = useAgentWorkers();
  const silent = (data ?? []).filter(
    (worker) => worker.connected && (!worker.online || worker.notice)
  );
  if (silent.length === 0) return null;
  return (
    <div className="flex gap-2 rounded-lg border border-amber-400/50 bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <ul className="min-w-0 space-y-1">
        {silent.map((worker) => (
          <li key={worker.id} className="break-words">
            {worker.online
              ? `${worker.name}: ${worker.notice}`
              : `${worker.name} はオフラインです${
                  worker.last_seen_at
                    ? `（最後の連絡 ${formatRunTime(worker.last_seen_at)}）`
                    : ''
                }。依頼は残り、PC が戻ったときに始まります。`}
          </li>
        ))}
      </ul>
    </div>
  );
}
