// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { ApiError } from '@/lib/errors'
import type {
  AgentRunDetail,
  AgentRunResult,
  AgentRunSummary,
  AgentRunTurn,
  AgentWorker,
} from '@/types/agent-run'

/** An API error the way the client throws it. */
export function apiError(status: number, detail: unknown) {
  return new ApiError(status, `HTTP ${status}`, { responseData: { detail } })
}

export function makeSummary(changes: Partial<AgentRunSummary> = {}): AgentRunSummary {
  return {
    id: 'run-1',
    title: '誤差を測る',
    excerpt: '刻み幅を変えて測る',
    status: 'review',
    worker_id: 'worker-1',
    worker_name: 'desktop',
    workspace: 'lab',
    repo: 'solver',
    task_id: 'task-1',
    task_title: '誤差を測る',
    task_goal_id: 'goal-1',
    project_id: 'project-1',
    project_title: '数値計算',
    parent_run_id: null,
    relation: null,
    cancel_requested: false,
    max_cost_usd: 10,
    total_cost_usd: 1.25,
    created_at: '2026-12-24T01:00:00Z',
    updated_at: '2026-12-24T02:00:00Z',
    closed_at: null,
    ...changes,
  }
}

export function makeResult(changes: Partial<AgentRunResult> = {}): AgentRunResult {
  return {
    summary: '誤差は小さい。',
    verdict: 'supports',
    verdict_reason: '基準を下回る',
    metrics: [{ name: '誤差', value: 0.2, unit: '%' }],
    figures: [],
    artifacts: [],
    reproduce: [],
    caveats: [],
    next_steps: [],
    ...changes,
  }
}

export function makeTurn(changes: Partial<AgentRunTurn> = {}): AgentRunTurn {
  return {
    id: 'turn-1',
    seq: 1,
    kind: 'initial',
    message: '',
    answer: null,
    outcome: 'result',
    question: null,
    result: makeResult(),
    facts: null,
    error_code: null,
    error_message: null,
    cost_usd: 1.25,
    started_at: '2026-12-24T01:00:00Z',
    finished_at: '2026-12-24T02:00:00Z',
    created_at: '2026-12-24T01:00:00Z',
    ...changes,
  }
}

export function makeRun(changes: Partial<AgentRunDetail> = {}): AgentRunDetail {
  return {
    ...makeSummary(),
    spec: {
      instructions: '刻み幅を変えて測る',
      question: '誤差は1/4になるか',
      parameters: [{ name: 'dt', value: 0.05 }],
      context: {
        project_title: '数値計算',
        goal_title: '精度',
        task_title: '誤差を測る',
        note_markdown: '背景',
      },
    },
    parent_result_shared: null,
    base_commit: 'a'.repeat(40),
    head_commit: 'b'.repeat(40),
    branch: 'hc/run-1',
    progress: [],
    turns: [makeTurn()],
    parent: null,
    children: [],
    figures: [],
    note_draft: '### 結果\n\n![図](attachment:figure-1)',
    ...changes,
  }
}

export function makeWorker(changes: Partial<AgentWorker> = {}): AgentWorker {
  return {
    id: 'worker-1',
    name: 'desktop',
    version: '1.0',
    online: true,
    connected: true,
    notice: null,
    last_seen_at: '2026-12-24T02:00:00Z',
    workspaces: [
      {
        key: 'lab',
        project_id: 'project-1',
        repos: ['solver'],
        default_repo: 'solver',
        max_cost_usd_per_turn: 10,
        max_minutes_per_turn: 60,
        jobs_enabled: false,
      },
    ],
    ...changes,
  }
}
