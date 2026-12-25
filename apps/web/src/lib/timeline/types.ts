// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import type { Commitment } from '@/types/commitment'
import type {
  ProjectTimelineData,
  TimelineGoal,
  TimelineTask,
} from '@/types/timeline'

export type { Commitment, ProjectTimelineData, TimelineGoal, TimelineTask }

export type WorkStatus = TimelineGoal['status']

/**
 * Where a goal sits in its lifecycle on the roadmap.
 * - done: finished, drawn from recorded work only
 * - active: started (in progress or has logged work)
 * - planned: not started yet, drawn as a projection
 */
export type GoalPhase = 'done' | 'active' | 'planned'

export interface Span {
  start: Date
  end: Date
}

export interface ScheduledTask {
  id: string
  title: string
  status: WorkStatus
  /** The weaker of the task's and its goal's commitment. */
  commitment: Commitment
  /** The task is less firm than its goal, so the goal finishes without it. */
  isExtra: boolean
  estimateHours: number
  /** Estimate-equivalent hours completed (drives progress). */
  doneHours: number
  remainingHours: number
  /** Hours actually logged, regardless of the estimate. */
  actualHours: number
  /** 0-1 */
  progress: number
  dueDate: Date | null
  /** Period in which work was logged (first log → last log). */
  actual: Span | null
  /** Projected window for the remaining work. */
  planned: Span | null
  /** Completion date (done) or projected completion date (open). */
  finish: Date | null
  isLate: boolean
  source: TimelineTask
}

/** Hours of a set of tasks, or of a whole project. */
export interface WorkTotals {
  estimateHours: number
  /** Estimate-equivalent hours completed (drives progress). */
  doneHours: number
  remainingHours: number
  /** Hours actually logged, regardless of the estimate. */
  actualHours: number
}

/** The tasks of a goal that are less firm than the goal itself. */
export interface GoalExtra extends WorkTotals {
  commitment: Exclude<Commitment, 'required'>
  /** Projected window for the remaining work; null when none is left. */
  planned: Span | null
}

/**
 * A goal as drawn on the roadmap. Its hours, progress, `planned`, `finish` and
 * delay cover the work as firm as the goal; less firm tasks are in `extras`.
 */
export interface ScheduledGoal {
  id: string
  title: string
  status: WorkStatus
  phase: GoalPhase
  /** The goal's own setting, or its firmest task's when every task is less firm. */
  commitment: Commitment
  /**
   * The commitment the goal is planned and counted as. Firmer than
   * `commitment` when an open goal that is firmer depends on it.
   */
  scheduledAs: Commitment
  extras: GoalExtra[]
  estimateHours: number
  /** Estimate-equivalent hours completed (drives progress). */
  doneHours: number
  remainingHours: number
  /** Hours actually logged, regardless of the estimate. */
  actualHours: number
  /** 0-1 */
  progress: number
  /** Recorded work: first log → last log (done) or → now (active). */
  actual: Span | null
  /** Projected window for the remaining work (sequential, capacity based). */
  planned: Span | null
  /** Overall horizontal extent of the goal on the chart, extras included. */
  start: Date
  end: Date
  /** Completion date (done, or `isWorkDone`) or projected completion date (open). */
  finish: Date
  /**
   * All work as firm as the goal is done: the goal is done, or open only for
   * its extras.
   */
  isWorkDone: boolean
  /**
   * The work is done but has no logs, so `finish` falls back to the last
   * update time and may not be the real completion date.
   */
  finishIsEstimated: boolean
  dueDate: Date | null
  /** Whole days the finish date is past the due date (0 when on time). */
  delayDays: number
  /** Predecessors shown on the chart. */
  dependencyIds: string[]
  /** Successors shown on the chart. */
  dependentIds: string[]
  /** Predecessors that are not finished yet. */
  waitingOnIds: string[]
  tasks: ScheduledTask[]
  source: TimelineGoal
}

export interface ScheduledLink {
  id: string
  fromId: string
  toId: string
  /**
   * The successor's projected work starts before the predecessor finishes,
   * which only happens when dependencies form a cycle.
   */
  conflict: boolean
}

/** The project's optional or stretch work. */
export interface ScheduleExtra extends WorkTotals {
  commitment: Exclude<Commitment, 'required'>
  /** When this work and all firmer work is projected to finish; null when none is left. */
  projectedEnd: Date | null
}

export interface TimelineSchedule {
  /** Ordered for display: finished goals first, then by projected start. */
  goals: ScheduledGoal[]
  links: ScheduledLink[]
  now: Date
  /** Earliest start and latest end over all goals and `now`. */
  extent: Span
  /** When the required work is projected to finish (null when none left). */
  projectedEnd: Date | null
  /** Required work only. */
  totals: WorkTotals & {
    /** 0-1 */
    progress: number
  }
  /** Optional and stretch work, for the ones the project has. */
  extras: ScheduleExtra[]
  weeklyHours: number
  hasCycle: boolean
  hiddenCancelledCount: number
  /** Open goals planned as required that are projected to miss their due date. */
  lateGoalCount: number
}

export type TimeScale = 'day' | 'week' | 'month' | 'fit'
