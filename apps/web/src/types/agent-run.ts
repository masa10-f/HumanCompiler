// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * Agent run types (hand-written; mirror apps/api agent_run_models.py).
 */

import type { NoteAttachment } from './context-note';

export type AgentRunStatus =
  | 'queued'
  | 'running'
  | 'waiting_job'
  | 'needs_input'
  | 'review'
  | 'failed'
  | 'interrupted'
  | 'done'
  | 'cancelled';

export type AgentRunRelation = 'replication' | 'variation';

export type AgentRunVerdict =
  | 'supports'
  | 'refutes'
  | 'inconclusive'
  | 'not_applicable';

export interface AgentRunContext {
  project_title: string | null;
  goal_title: string | null;
  task_title: string | null;
  note_markdown: string;
}

export interface AgentRunContextPreview {
  context: AgentRunContext;
  /** The note was longer than a run takes, and its end was cut. */
  truncated: boolean;
}

export interface AgentRunParameter {
  name: string;
  value: string | number | boolean;
}

export interface AgentRunSpec {
  instructions: string;
  question?: string | null;
  method?: string | null;
  supports_if?: string | null;
  refutes_if?: string | null;
  parameters?: AgentRunParameter[];
  context: AgentRunContext;
}

export interface AgentRunSummary {
  id: string;
  title: string;
  /** The first line of the instructions: runs on one task share its title. */
  excerpt: string;
  status: AgentRunStatus;
  worker_id: string;
  worker_name: string;
  workspace: string;
  repo: string;
  task_id: string | null;
  task_title: string | null;
  task_goal_id: string | null;
  project_id: string | null;
  project_title: string | null;
  parent_run_id: string | null;
  relation: AgentRunRelation | null;
  cancel_requested: boolean;
  max_cost_usd: number;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
}

export interface AgentRunMetric {
  name: string;
  value: number | string;
  unit?: string | null;
  uncertainty?: number | string | null;
  condition?: string | null;
}

export interface AgentRunFigure {
  path: string;
  caption: string;
  /** null when the worker could not send the image. */
  attachment_id: string | null;
}

export interface AgentRunArtifact {
  path: string;
  description: string;
}

/** What the agent says it found. Nothing here is checked by the API. */
export interface AgentRunResult {
  summary: string;
  verdict: AgentRunVerdict;
  verdict_reason: string;
  metrics: AgentRunMetric[];
  figures: AgentRunFigure[];
  artifacts: AgentRunArtifact[];
  reproduce: string[];
  caveats: string[];
  next_steps: string[];
}

export type AgentRunTurnKind = 'initial' | 'feedback' | 'answer' | 'resume';

export type AgentRunOutcome =
  | 'result'
  | 'question'
  | 'job_approval'
  | 'error'
  | 'interrupted'
  | 'cancelled';

export interface AgentRunTurn {
  id: string;
  seq: number;
  kind: AgentRunTurnKind;
  message: string;
  answer: Record<string, unknown> | null;
  outcome: AgentRunOutcome | null;
  question: Record<string, unknown> | null;
  result: AgentRunResult | null;
  /** What the worker measured, apart from what the agent says. */
  facts: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
  cost_usd: number | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface AgentRunProgress {
  at: string;
  text: string;
}

export interface AgentRunDetail extends AgentRunSummary {
  spec: AgentRunSpec;
  parent_result_shared: boolean | null;
  base_commit: string | null;
  head_commit: string | null;
  branch: string | null;
  progress: AgentRunProgress[];
  turns: AgentRunTurn[];
  parent: AgentRunSummary | null;
  children: AgentRunSummary[];
  figures: NoteAttachment[];
  /** Only while the run waits for review. */
  note_draft: string | null;
}

export interface AgentRunListFilters {
  status?: readonly AgentRunStatus[];
  task_id?: string;
  project_id?: string;
  limit?: number;
  offset?: number;
}

export interface AgentRunListResponse {
  items: AgentRunSummary[];
  total: number;
}

export interface AgentRunsWaiting {
  waiting_count: number;
  by_status: Partial<Record<AgentRunStatus, number>>;
  latest: AgentRunSummary[];
}

/** A new run on a task. */
export interface AgentRunRequest {
  worker_id: string;
  workspace: string;
  repo: string;
  task_id: string;
  max_cost_usd?: number;
  spec: AgentRunSpec;
}

/** A new run that repeats another, where that one ran. */
export type AgentRunRepeatRequest = {
  parent_run_id: string;
  start_from: 'base' | 'head';
  max_cost_usd?: number;
} & (
  | { relation: 'replication'; message?: string }
  | { relation: 'variation'; spec: AgentRunSpec; share_parent_result: boolean }
);

export type AgentRunCreateRequest = AgentRunRequest | AgentRunRepeatRequest;

export interface AgentRunResumeRequest {
  message?: string;
  max_cost_usd?: number;
}

export interface AgentRunAcceptRequest {
  /** Added to the log as sent; left out, nothing is written. */
  note_markdown?: string;
  complete_task?: boolean;
}

export interface AgentWorkspace {
  key: string;
  project_id: string;
  repos: string[];
  default_repo: string | null;
  max_cost_usd_per_turn: number;
  max_minutes_per_turn: number;
  jobs_enabled: boolean;
}

export interface AgentWorker {
  id: string;
  name: string;
  version: string;
  online: boolean;
  /** False once the worker's token is revoked. */
  connected: boolean;
  /** Why the worker takes no runs now. */
  notice: string | null;
  last_seen_at: string | null;
  workspaces: AgentWorkspace[];
}
