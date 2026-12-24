/**
 * Centralized query key definitions for React Query
 * Ensures consistency across the application
 */

import type { AgentRunListFilters } from '@/types/agent-run';
import type { ProposalListFilters } from '@/types/proposal';

export const queryKeys = {
  // Dashboard keys
  dashboard: {
    all: ['dashboard'] as const,
    dailyNotes: (limit: number) =>
      [...queryKeys.dashboard.all, 'daily-notes', { limit }] as const,
    recentItems: (limit = 5) =>
      [...queryKeys.dashboard.all, 'recent-items', { limit }] as const,
  },

  // Project keys
  projects: {
    all: ['projects'] as const,
    options: () => [...queryKeys.projects.all, 'options'] as const,
    details: () => [...queryKeys.projects.all, 'detail'] as const,
    detail: (id: string) => [...queryKeys.projects.details(), id] as const,
  },

  // Goal keys
  goals: {
    all: ['goals'] as const,
    lists: () => [...queryKeys.goals.all, 'list'] as const,
    list: (filters: string) => [...queryKeys.goals.lists(), { filters }] as const,
    details: () => [...queryKeys.goals.all, 'detail'] as const,
    detail: (id: string) => [...queryKeys.goals.details(), id] as const,
    byProject: (projectId: string) => [...queryKeys.goals.all, 'project', projectId] as const,
  },

  // Task keys
  tasks: {
    all: ['tasks'] as const,
    lists: () => [...queryKeys.tasks.all, 'list'] as const,
    list: (filters: string) => [...queryKeys.tasks.lists(), { filters }] as const,
    details: () => [...queryKeys.tasks.all, 'detail'] as const,
    detail: (id: string) => [...queryKeys.tasks.details(), id] as const,
    byGoal: (goalId: string) => [...queryKeys.tasks.all, 'goal', goalId] as const,
    byProject: (projectId: string) => [...queryKeys.tasks.all, 'project', projectId] as const,
  },

  // Log keys
  logs: {
    all: ['logs'] as const,
    lists: () => [...queryKeys.logs.all, 'list'] as const,
    list: (filters: string) => [...queryKeys.logs.lists(), { filters }] as const,
    details: () => [...queryKeys.logs.all, 'detail'] as const,
    detail: (id: string) => [...queryKeys.logs.details(), id] as const,
    byTask: (taskId: string) => [...queryKeys.logs.all, 'task', taskId] as const,
    batches: () => [...queryKeys.logs.all, 'batch'] as const,
    batch: (taskIds: string[], skip = 0, limit = 50) => [...queryKeys.logs.batches(), { skip, limit }, ...[...taskIds].sort()] as const,
  },

  // Progress keys
  progress: {
    all: ['progress'] as const,
    project: (projectId: string) => [...queryKeys.progress.all, 'project', projectId] as const,
    goal: (goalId: string) => [...queryKeys.progress.all, 'goal', goalId] as const,
    task: (taskId: string) => [...queryKeys.progress.all, 'task', taskId] as const,
  },

  // Schedule keys
  schedule: {
    all: ['schedule'] as const,
    daily: (date: string) => [...queryKeys.schedule.all, 'daily', date] as const,
  },

  // Weekly rhythm (weekday template for daily notes)
  weeklyRhythm: {
    all: ['weeklyRhythm'] as const,
    current: () => [...queryKeys.weeklyRhythm.all, 'current'] as const,
  },

  // Weekly notes (one note per week)
  weeklyNotes: {
    all: ['weeklyNotes'] as const,
    lists: () => [...queryKeys.weeklyNotes.all, 'list'] as const,
    list: (limit: number) => [...queryKeys.weeklyNotes.lists(), { limit }] as const,
    dailyNotes: (weekStart: string) =>
      [...queryKeys.weeklyNotes.all, 'daily-notes', weekStart] as const,
  },

  // User settings keys
  userSettings: {
    all: ['userSettings'] as const,
    current: () => [...queryKeys.userSettings.all, 'current'] as const,
    weekStart: () => [...queryKeys.userSettings.all, 'week-start'] as const,
  },

  // Images attached to notes
  noteAttachments: {
    all: ['noteAttachments'] as const,
    usage: () => [...queryKeys.noteAttachments.all, 'usage'] as const,
  },

  // AI keys
  ai: {
    all: ['ai'] as const,
    workloadAnalysis: () => [...queryKeys.ai.all, 'workloadAnalysis'] as const,
    priorities: () => [...queryKeys.ai.all, 'priorities'] as const,
  },

  // Task dependencies keys
  taskDependencies: {
    all: ['taskDependencies'] as const,
    byTask: (taskId: string) => [...queryKeys.taskDependencies.all, 'task', taskId] as const,
  },

  // Work session keys
  workSessions: {
    all: ['workSessions'] as const,
    current: () => [...queryKeys.workSessions.all, 'current'] as const,
    history: (skip?: number, limit?: number) =>
      [...queryKeys.workSessions.all, 'history', { skip, limit }] as const,
    // Under 'history', so whatever refreshes the session history refreshes these.
    records: () => [...queryKeys.workSessions.all, 'history', 'records'] as const,
    recordsPage: (skip?: number, limit?: number) =>
      [...queryKeys.workSessions.records(), { skip, limit }] as const,
    byTask: (taskId: string, skip?: number, limit?: number) =>
      [...queryKeys.workSessions.all, 'task', taskId, { skip, limit }] as const,
    detail: (id: string) => [...queryKeys.workSessions.all, 'detail', id] as const,
    unresponsive: () => [...queryKeys.workSessions.all, 'unresponsive'] as const,
  },

  // Reschedule keys (Issue #227)
  reschedule: {
    all: ['reschedule'] as const,
    suggestions: () => [...queryKeys.reschedule.all, 'suggestions'] as const,
    suggestion: (id: string) => [...queryKeys.reschedule.all, 'suggestion', id] as const,
    decisions: (limit?: number) => [...queryKeys.reschedule.all, 'decisions', { limit }] as const,
  },

  // Agent proposal inbox
  proposals: {
    all: ['proposals'] as const,
    list: (filters: ProposalListFilters) =>
      [...queryKeys.proposals.all, 'list', filters] as const,
    summary: () => [...queryKeys.proposals.all, 'summary'] as const,
  },

  // Agent runs, and the workers that carry them out
  agentRuns: {
    all: ['agentRuns'] as const,
    list: (filters: AgentRunListFilters) =>
      [...queryKeys.agentRuns.all, 'list', filters] as const,
    summary: () => [...queryKeys.agentRuns.all, 'summary'] as const,
    detail: (id: string) => [...queryKeys.agentRuns.all, 'detail', id] as const,
    workers: () => [...queryKeys.agentRuns.all, 'workers'] as const,
  },
} as const;

// Export type for type safety
export type QueryKeys = typeof queryKeys;
