// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * React Query hooks for agent runs.
 */

import { useCallback, useRef } from 'react';
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { agentRunsApi } from '@/lib/api';
import { ApiError } from '@/lib/errors';
import { queryKeys } from '@/lib/query-keys';
import type {
  AgentRunAcceptRequest,
  AgentRunCreateRequest,
  AgentRunDetail,
  AgentRunListFilters,
  AgentRunResumeRequest,
} from '@/types/agent-run';

/** How often an open run that is queued or running is read again. */
export const RUN_POLL_MS = 10_000;
/** The same for a run whose job may compute for hours. */
export const JOB_POLL_MS = 60_000;

/** One page of runs, the last changed first. */
export function useAgentRuns(filters: AgentRunListFilters) {
  return useQuery({
    queryKey: queryKeys.agentRuns.list(filters),
    queryFn: () => agentRunsApi.list(filters),
    staleTime: 30 * 1000,
    refetchOnWindowFocus: true,
    placeholderData: keepPreviousData,
  });
}

/** How many runs wait for the user, and the newest. Refreshed like proposals. */
export function useAgentRunSummary(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: queryKeys.agentRuns.summary(),
    queryFn: () => agentRunsApi.summary(),
    enabled: options?.enabled,
    staleTime: 30 * 1000,
    refetchOnWindowFocus: true,
  });
}

/**
 * One run. Read again while it is with the worker (not in a hidden tab); in any
 * other state it changes only through the user.
 */
export function useAgentRun(runId: string, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: queryKeys.agentRuns.detail(runId),
    queryFn: () => agentRunsApi.get(runId),
    enabled: options?.enabled,
    staleTime: 5 * 1000,
    refetchOnWindowFocus: true,
    refetchInterval: (query) => {
      const run = query.state.data;
      if (run?.status === 'queued' || run?.status === 'running') return RUN_POLL_MS;
      if (run?.status !== 'waiting_job') return false;
      // The worker stops a job within seconds of the user's cancel.
      return run.cancel_requested ? RUN_POLL_MS : JOB_POLL_MS;
    },
  });
}

/** The user's workers and the folders they offer. */
export function useAgentWorkers(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: queryKeys.agentRuns.workers(),
    queryFn: async () => (await agentRunsApi.workers()).items,
    enabled: options?.enabled,
    staleTime: 10 * 1000,
    refetchOnWindowFocus: true,
  });
}

/** Shows the run the API answered with, and refreshes what else shows runs. */
function useShowRun() {
  const queryClient = useQueryClient();
  return async (run: AgentRunDetail) => {
    // Lists, counts and other runs go stale; this one was just answered.
    queryClient.invalidateQueries({
      queryKey: queryKeys.agentRuns.all,
      predicate: ({ queryKey }) => !(queryKey[1] === 'detail' && queryKey[2] === run.id),
    });
    // A read of the run that is under way would put the old state back.
    await queryClient.cancelQueries({ queryKey: queryKeys.agentRuns.detail(run.id) });
    queryClient.setQueryData(queryKeys.agentRuns.detail(run.id), run);
  };
}

function newKey(): string {
  // randomUUID is missing on a plain http origin (a phone on the local network).
  return (
    globalThis.crypto?.randomUUID?.() ??
    `${Date.now()}-${Math.random().toString(36).slice(2)}`
  );
}

/**
 * Ask for a run. The same request sent again after a failure carries the same
 * key, so an answer lost on the way does not become a second run; a request
 * that was changed in between gets a new one.
 */
export function useCreateAgentRun() {
  const showRun = useShowRun();
  const last = useRef<{ body: string; key: string } | null>(null);
  const keyFor = useCallback((request: AgentRunCreateRequest) => {
    const body = JSON.stringify(request);
    if (last.current?.body !== body) last.current = { body, key: newKey() };
    return last.current.key;
  }, []);
  return useMutation({
    mutationFn: (request: AgentRunCreateRequest) =>
      agentRunsApi.create(request, keyFor(request)),
    onSuccess: (run) => {
      // Asking for the same thing once more is a new run.
      last.current = null;
      return showRun(run);
    },
  });
}

/**
 * What the user can do with a run. When another tab was first (409), the run
 * is read again, so the page offers what its new state allows.
 */
function useRunAction<T>(
  runId: string,
  act: (value: T) => Promise<AgentRunDetail>,
  onDone?: () => void
) {
  const queryClient = useQueryClient();
  const showRun = useShowRun();
  return useMutation({
    mutationFn: act,
    onSuccess: (run) => {
      onDone?.();
      return showRun(run);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.statusCode === 409) {
        queryClient.invalidateQueries({ queryKey: queryKeys.agentRuns.detail(runId) });
      }
    },
  });
}

export function useSendRunFeedback(runId: string) {
  return useRunAction(runId, (message: string) => agentRunsApi.feedback(runId, message));
}

export function useResumeRun(runId: string) {
  return useRunAction(runId, (body: AgentRunResumeRequest) =>
    agentRunsApi.resume(runId, body)
  );
}

export function useCancelRun(runId: string) {
  return useRunAction(runId, (_: void) => agentRunsApi.cancel(runId));
}

/** Closing a run can also complete its task. */
export function useAcceptRun(runId: string) {
  const queryClient = useQueryClient();
  return useRunAction(
    runId,
    (body: AgentRunAcceptRequest) => agentRunsApi.accept(runId, body),
    () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.goals.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.dashboard.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.progress.all });
    }
  );
}
