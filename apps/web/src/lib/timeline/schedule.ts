// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * Capacity-based roadmap scheduling.
 *
 * The project is worked on by one person with a fixed weekly capacity, so the
 * remaining work of the open goals is laid out one after another starting
 * today (never in parallel). The order respects goal dependencies and, among
 * goals that are ready, prefers work already in progress, then the earliest
 * (dependency-propagated) deadline, then the original order.
 *
 * Required work is laid out first, then optional, then stretch work, so the
 * projected completion says when the required work is done. A goal that a
 * firmer open goal depends on is planned with that goal.
 *
 * Past work is drawn from the recorded work logs, so finished goals show when
 * they actually happened rather than a guess.
 */

import { COMMITMENTS } from '@/types/commitment'
import { parseOptionalDate } from './utils'
import type {
  Commitment,
  GoalExtra,
  GoalPhase,
  ProjectTimelineData,
  ScheduledGoal,
  ScheduledLink,
  ScheduledTask,
  Span,
  TimelineGoal,
  TimelineSchedule,
  TimelineTask,
  WorkTotals,
} from './types'

export const DAY_MS = 24 * 60 * 60 * 1000

/** Share of the estimate assumed to remain when a task overran its estimate. */
const OVERRUN_REMAINING_RATIO = 0.1

export interface ScheduleOptions {
  weeklyHours: number
  now?: Date
}

interface TaskMetrics {
  estimate: number
  done: number
  remaining: number
}

function taskMetrics(task: TimelineTask): TaskMetrics {
  const estimate = Math.max(0, Number(task.estimate_hours) || 0)
  if (task.status === 'cancelled') return { estimate: 0, done: 0, remaining: 0 }
  if (task.status === 'completed') return { estimate, done: estimate, remaining: 0 }

  const actual = Math.max(0, Number(task.actual_hours) || 0)
  const done = Math.min(actual, estimate)
  let remaining = estimate - done
  if (remaining <= 0 && estimate > 0) {
    remaining = estimate * OVERRUN_REMAINING_RATIO
  }
  return { estimate, done, remaining }
}

/** Position in COMMITMENTS: 0 is required, higher is less firm. */
const rankOf = (commitment: Commitment | undefined) =>
  Math.max(0, COMMITMENTS.indexOf(commitment ?? 'required'))

type ExtraCommitment = GoalExtra['commitment']
const EXTRA_COMMITMENTS: ExtraCommitment[] = ['optional', 'stretch']

/** A task is at most as firm as its goal. */
const taskRank = (goal: TimelineGoal, task: TimelineTask) =>
  Math.max(rankOf(goal.commitment), rankOf(task.commitment))

/** Tasks as firm as this are the goal itself; less firm ones are its extras. */
function goalRank(goal: TimelineGoal): number {
  const ranks = goal.tasks
    .filter((task) => task.status !== 'cancelled')
    .map((task) => taskRank(goal, task))
  return ranks.length > 0 ? Math.min(...ranks) : rankOf(goal.commitment)
}

const NO_WORK: WorkTotals = { estimateHours: 0, doneHours: 0, remainingHours: 0, actualHours: 0 }

const addWork = (a: WorkTotals, b: WorkTotals): WorkTotals => ({
  estimateHours: a.estimateHours + b.estimateHours,
  doneHours: a.doneHours + b.doneHours,
  remainingHours: a.remainingHours + b.remainingHours,
  actualHours: a.actualHours + b.actualHours,
})

function sumTasks(tasks: TimelineTask[], goalDone: boolean): WorkTotals {
  const total = tasks.reduce((sum, task) => {
    const { estimate, done, remaining } = taskMetrics(task)
    return addWork(sum, {
      estimateHours: estimate,
      doneHours: done,
      remainingHours: remaining,
      // Effort actually spent, so hours logged on cancelled tasks count too.
      actualHours: Math.max(0, Number(task.actual_hours) || 0),
    })
  }, NO_WORK)
  return goalDone ? { ...total, doneHours: total.estimateHours, remainingHours: 0 } : total
}

/** When the last of the finished tasks was done: by its logs, else its last update. */
function completionOf(tasks: TimelineTask[], now: Date) {
  const finished = tasks.filter((task) => task.status === 'completed')
  const lastLogs = finished.map((task) => parseOptionalDate(task.last_logged_at ?? null))
  const latest = maxDate(
    ...finished.map((task, index) => lastLogs[index] ?? parseOptionalDate(task.updated_at)),
  )
  return { finish: minDate(latest, now) ?? now, isEstimated: lastLogs.some((log) => !log) }
}

const ratio = (done: number, remaining: number) =>
  done + remaining > 0 ? done / (done + remaining) : 0

const maxDate = (...dates: Array<Date | null | undefined>): Date | null =>
  dates.reduce<Date | null>(
    (latest, date) => (date && (!latest || date > latest) ? date : latest),
    null,
  )

const minDate = (...dates: Array<Date | null | undefined>): Date | null =>
  dates.reduce<Date | null>(
    (earliest, date) =>
      date && (!earliest || date < earliest) ? date : earliest,
    null,
  )

/**
 * Due dates are stored as 00:00 JST of the due day; the deadline is the end of
 * that day.
 */
export function deadlineOf(dueDate: Date | null): Date | null {
  return dueDate ? new Date(dueDate.getTime() + DAY_MS) : null
}

function delayInDays(finish: Date | null, dueDate: Date | null): number {
  const deadline = deadlineOf(dueDate)
  if (!finish || !deadline || finish <= deadline) return 0
  return Math.ceil((finish.getTime() - deadline.getTime()) / DAY_MS)
}

interface GoalDraft {
  goal: TimelineGoal
  index: number
  /** Rank of the goal's own work (see goalRank). */
  rank: number
  /** Rank the goal is planned as: firmer than `rank` if a firmer goal needs it. */
  plannedRank: number
  work: WorkTotals
  extras: Array<WorkTotals & { commitment: ExtraCommitment }>
  /** Set when the goal is open but its own work is done and only extras are left. */
  workDone: { finish: Date; isEstimated: boolean } | null
  phase: GoalPhase
  actualStart: Date | null
  actualEnd: Date | null
  dueDate: Date | null
  deps: string[]
}

/** Weekly hours used when no positive capacity is given. */
const FALLBACK_WEEKLY_HOURS = 0.5

export function buildSchedule(
  data: ProjectTimelineData,
  options: ScheduleOptions,
): TimelineSchedule {
  const now = options.now ?? new Date()
  // Capacity from the settings can be well under an hour a week (a small
  // effort ratio); keep any positive value and fall back only for none.
  const requestedHours = Number(options.weeklyHours)
  const weeklyHours =
    Number.isFinite(requestedHours) && requestedHours > 0
      ? requestedHours
      : FALLBACK_WEEKLY_HOURS
  const msPerHour = (7 * DAY_MS) / weeklyHours
  const durationMs = (hours: number) => hours * msPerHour

  const visibleGoals = data.goals.filter((goal) => goal.status !== 'cancelled')
  const visibleIds = new Set(visibleGoals.map((goal) => goal.id))

  const drafts = new Map<string, GoalDraft>()
  visibleGoals.forEach((goal, index) => {
    const isDone = goal.status === 'completed'
    const rank = goalRank(goal)
    const extras = EXTRA_COMMITMENTS.filter((commitment) => rankOf(commitment) > rank).flatMap(
      (commitment) => {
        const tasks = goal.tasks.filter((task) => taskRank(goal, task) === rankOf(commitment))
        // Cancelled tasks alone are not an extra; their logged hours stay with the goal.
        return tasks.some((task) => task.status !== 'cancelled')
          ? [{ commitment, ...sumTasks(tasks, isDone) }]
          : []
      },
    )
    const extraRanks = extras.map((extra) => rankOf(extra.commitment))
    const ownTasks = goal.tasks.filter((task) => !extraRanks.includes(taskRank(goal, task)))
    let work = sumTasks(ownTasks, isDone)
    // Fall back to the goal's own estimate only when it has no tasks at all;
    // a goal whose tasks were all cancelled has no planned work left.
    if (goal.tasks.length === 0) {
      const estimate = Math.max(0, Number(goal.estimate_hours) || 0)
      work = {
        ...NO_WORK,
        estimateHours: estimate,
        doneHours: isDone ? estimate : 0,
        remainingHours: isDone ? 0 : estimate,
      }
    }

    const phase: GoalPhase = isDone
      ? 'done'
      : goal.status === 'in_progress' ||
          work.doneHours > 0 ||
          extras.some((extra) => extra.doneHours > 0)
        ? 'active'
        : 'planned'

    drafts.set(goal.id, {
      goal,
      index,
      rank,
      plannedRank: rank,
      work,
      extras,
      workDone:
        !isDone && extras.length > 0 && work.remainingHours <= 0 ? completionOf(ownTasks, now) : null,
      phase,
      actualStart: parseOptionalDate(goal.actual_start_date ?? null),
      actualEnd: parseOptionalDate(goal.actual_end_date ?? null),
      dueDate: parseOptionalDate(goal.due_date),
      deps: Array.from(
        new Set(goal.dependencies.filter((id) => id !== goal.id && visibleIds.has(id))),
      ),
    })
  })

  const successors = new Map<string, string[]>()
  drafts.forEach((draft) => {
    draft.deps.forEach((depId) => {
      const list = successors.get(depId) ?? []
      list.push(draft.goal.id)
      successors.set(depId, list)
    })
  })

  // A goal needs its predecessors, so they are at least as firm as it. One that
  // is finished stays counted that way, so finishing it never lowers progress;
  // one still open after its successor's own work finished was not needed for that
  // work, only for the extras that are left.
  // Ranks only ever drop, so this ends even with dependency cycles.
  const firmed = visibleGoals.map((goal) => goal.id)
  while (firmed.length > 0) {
    const draft = drafts.get(firmed.pop()!)!
    const openRank =
      draft.phase === 'done' || draft.workDone
        ? Math.min(
            ...draft.extras
              .filter((extra) => extra.remainingHours > 0)
              .map((extra) => rankOf(extra.commitment)),
          )
        : draft.plannedRank
    for (const depId of draft.deps) {
      const dep = drafts.get(depId)!
      const neededRank = dep.phase === 'done' ? draft.plannedRank : openRank
      if (dep.plannedRank <= neededRank) continue
      dep.plannedRank = neededRank
      firmed.push(depId)
    }
  }

  const openIds = visibleGoals
    .map((goal) => goal.id)
    .filter((id) => drafts.get(id)!.phase !== 'done')
  const openSet = new Set(openIds)
  const openDepsOf = (id: string) =>
    drafts.get(id)!.deps.filter((depId) => openSet.has(depId))

  // Topological order over open goals (Kahn) to propagate deadlines backwards.
  const inDegree = new Map(openIds.map((id) => [id, openDepsOf(id).length]))
  const queue = openIds.filter((id) => inDegree.get(id) === 0)
  const topoOrder: string[] = []
  while (queue.length > 0) {
    const id = queue.shift()!
    topoOrder.push(id)
    for (const next of successors.get(id) ?? []) {
      if (!openSet.has(next)) continue
      const degree = (inDegree.get(next) ?? 0) - 1
      inDegree.set(next, degree)
      if (degree === 0) queue.push(next)
    }
  }
  let hasCycle = topoOrder.length !== openIds.length

  // A goal must finish early enough for its successors to meet their deadlines.
  // A less firm successor does not count: its deadline must not reorder firmer work.
  const effectiveDeadline = new Map<string, number>()
  // Goals in a dependency cycle never get an effective deadline from the
  // topological pass, so fall back to their own deadline.
  const deadlineFor = (id: string) =>
    effectiveDeadline.get(id) ?? deadlineOf(drafts.get(id)!.dueDate)?.getTime() ?? Infinity
  for (const id of [...topoOrder].reverse()) {
    const draft = drafts.get(id)!
    let deadline = deadlineOf(draft.dueDate)?.getTime() ?? Infinity
    for (const next of successors.get(id) ?? []) {
      if (!openSet.has(next) || drafts.get(next)!.plannedRank > draft.plannedRank) continue
      const nextDeadline = deadlineFor(next)
      const nextDuration = durationMs(drafts.get(next)!.work.remainingHours)
      deadline = Math.min(deadline, nextDeadline - nextDuration)
    }
    effectiveDeadline.set(id, deadline)
  }

  // What is laid out: the work of each open goal, and separately each goal's
  // remaining extras.
  interface WorkUnit {
    id: string
    rank: number
    duration: number
    deadline: number
    /** An extra has a phase of its own: its goal being started does not start it. */
    phase: GoalPhase
    draft: GoalDraft
    /**
     * Goals that must be planned first. An extra's own goal is firmer, so it
     * already is, and so are that goal's prerequisites while its work is open.
     */
    deps: string[]
  }
  const extraId = (goalId: string, commitment: ExtraCommitment) => `${goalId}:${commitment}`
  const units = openIds.flatMap((id): WorkUnit[] => {
    const draft = drafts.get(id)!
    return [
      {
        id,
        rank: draft.plannedRank,
        duration: durationMs(draft.work.remainingHours),
        deadline: deadlineFor(id),
        phase: draft.phase,
        draft,
        // Finished work waits for nothing; only the extras are still to come.
        deps: draft.workDone ? [] : openDepsOf(id),
      },
      ...draft.extras
        .filter((extra) => extra.remainingHours > 0)
        .map((extra) => ({
          id: extraId(id, extra.commitment),
          rank: rankOf(extra.commitment),
          duration: durationMs(extra.remainingHours),
          deadline: deadlineOf(draft.dueDate)?.getTime() ?? Infinity,
          phase: extra.doneHours > 0 ? ('active' as const) : ('planned' as const),
          draft,
          deps: draft.workDone ? openDepsOf(id) : [],
        })),
    ]
  })

  const priority = (a: WorkUnit, b: WorkUnit) => {
    if (a.phase !== b.phase) return a.phase === 'active' ? -1 : 1
    if (a.deadline !== b.deadline) return a.deadline < b.deadline ? -1 : 1
    return a.draft.index - b.draft.index
  }

  // Sequential list scheduling from today, one commitment after the other.
  const planned = new Map<string, Span>()
  const scheduleOrder: string[] = []
  const projectedEnds = new Map<Commitment, Date>()
  let cursor = now.getTime()
  COMMITMENTS.forEach((commitment, rank) => {
    const pending = new Set(units.filter((unit) => unit.rank === rank))
    if (pending.size === 0) return
    const hasOpenWork = Array.from(pending).some(
      (unit) => unit.id !== unit.draft.goal.id || !unit.draft.workDone,
    )
    while (pending.size > 0) {
      let ready = Array.from(pending).filter((unit) =>
        unit.deps.every((depId) => planned.has(depId)),
      )
      if (ready.length === 0) {
        hasCycle = true
        ready = Array.from(pending)
      }
      ready.sort(priority)
      let unit = ready[0]!
      // Work in progress goes first, unless a not-yet-started goal would miss
      // a deadline it can still meet by going first. It may only jump ahead if
      // that keeps every ready in-progress goal that is on time on time (never
      // trade one miss for another).
      if (unit.phase === 'active') {
        const activeQueue = ready.filter((candidate) => candidate.phase === 'active')
        const firstActiveDuration = unit.duration
        const keepsActiveOnTime = (shift: number) => {
          let finish = cursor
          for (const active of activeQueue) {
            finish += active.duration
            if (finish <= active.deadline && finish + shift > active.deadline) return false
          }
          return true
        }
        const rescue = ready
          .filter((candidate) => candidate.phase === 'planned')
          .find(
            ({ deadline, duration }) =>
              Number.isFinite(deadline) &&
              cursor + duration <= deadline &&
              cursor + firstActiveDuration + duration > deadline &&
              keepsActiveOnTime(duration),
          )
        if (rescue) unit = rescue
      }
      const start = cursor
      const end = start + unit.duration
      planned.set(unit.id, { start: new Date(start), end: new Date(end) })
      if (unit.id === unit.draft.goal.id) scheduleOrder.push(unit.id)
      pending.delete(unit)
      cursor = end
    }
    if (hasOpenWork) projectedEnds.set(commitment, new Date(cursor))
  })

  const scheduled = new Map<string, ScheduledGoal>()
  drafts.forEach((draft, id) => {
    const { goal, work, phase, workDone } = draft
    const plan = workDone ? null : (planned.get(id) ?? null)
    const extras: GoalExtra[] = draft.extras.map((extra) => ({
      ...extra,
      planned: planned.get(extraId(id, extra.commitment)) ?? null,
    }))

    let actual: Span | null = null
    let finish: Date
    let finishIsEstimated = false
    if (phase === 'done') {
      // Without work logs the completion date is only known approximately.
      finishIsEstimated = !draft.actualEnd && !draft.actualStart
      const updatedAt = parseOptionalDate(goal.updated_at)
      const completedAt =
        minDate(maxDate(draft.actualEnd, draft.actualStart) ?? updatedAt ?? now, now) ?? now
      const start =
        draft.actualStart && draft.actualStart <= completedAt
          ? draft.actualStart
          : new Date(completedAt.getTime() - durationMs(work.estimateHours))
      actual = { start, end: completedAt }
      finish = completedAt
    } else {
      // Only started goals show recorded work; logs that belong solely to
      // cancelled tasks don't make a goal look in progress.
      if (phase === 'active' && draft.actualStart && draft.actualStart < now) {
        actual = { start: draft.actualStart, end: now }
      }
      finish = workDone?.finish ?? plan?.end ?? now
      finishIsEstimated = workDone?.isEstimated ?? false
    }

    const start = minDate(actual?.start, plan?.start, workDone?.finish) ?? now
    const end =
      maxDate(actual?.end, plan?.end, ...extras.map((extra) => extra.planned?.end)) ?? now

    scheduled.set(id, {
      id,
      title: goal.title,
      status: goal.status,
      phase,
      commitment: COMMITMENTS[draft.rank]!,
      scheduledAs: COMMITMENTS[draft.plannedRank]!,
      ...work,
      extras,
      progress: phase === 'done' ? 1 : ratio(work.doneHours, work.remainingHours),
      actual,
      planned: plan,
      start,
      end,
      finish,
      isWorkDone: phase === 'done' || workDone !== null,
      finishIsEstimated,
      dueDate: draft.dueDate,
      // An estimated completion date can't tell whether the goal was late.
      delayDays: finishIsEstimated ? 0 : delayInDays(finish, draft.dueDate),
      dependencyIds: draft.deps,
      dependentIds: successors.get(id) ?? [],
      waitingOnIds: openDepsOf(id),
      tasks: scheduleTasks(draft, plan, extras, durationMs, now),
      source: goal,
    })
  })

  const doneGoals = Array.from(scheduled.values())
    .filter((goal) => goal.phase === 'done')
    .sort((a, b) => a.finish.getTime() - b.finish.getTime() || a.start.getTime() - b.start.getTime())
  const goals = [...doneGoals, ...scheduleOrder.map((id) => scheduled.get(id)!)]

  const links: ScheduledLink[] = []
  goals.forEach((goal) => {
    goal.dependencyIds.forEach((depId) => {
      const from = scheduled.get(depId)
      if (!from) return
      links.push({
        id: `${depId}->${goal.id}`,
        fromId: depId,
        toId: goal.id,
        // Only the projected plan can violate a dependency (which happens
        // with cycles); work already logged early is history, not a conflict.
        conflict:
          goal.planned !== null &&
          goal.planned.start.getTime() < from.finish.getTime() - 60_000,
      })
    })
  })

  const totalsFor = (commitment: Commitment) =>
    goals.reduce((sum, goal) => {
      const extra = goal.extras.find((item) => item.commitment === commitment)
      const total = goal.scheduledAs === commitment ? addWork(sum, goal) : sum
      return extra ? addWork(total, extra) : total
    }, NO_WORK)
  const totals = totalsFor('required')
  const extras = EXTRA_COMMITMENTS.filter((commitment) =>
    goals.some(
      (goal) =>
        goal.scheduledAs === commitment ||
        goal.extras.some((extra) => extra.commitment === commitment),
    ),
  ).map((commitment) => ({
    commitment,
    ...totalsFor(commitment),
    projectedEnd: projectedEnds.get(commitment) ?? null,
  }))

  const extentStart = minDate(now, ...goals.map((goal) => goal.start)) ?? now
  const extentEnd = maxDate(now, ...goals.map((goal) => goal.end)) ?? now

  return {
    goals,
    links,
    now,
    extent: { start: extentStart, end: extentEnd },
    projectedEnd: projectedEnds.get('required') ?? null,
    totals: { ...totals, progress: ratio(totals.doneHours, totals.remainingHours) },
    extras,
    weeklyHours,
    hasCycle,
    hiddenCancelledCount: data.goals.length - visibleGoals.length,
    // Deadline risk is about open work; finished goals are history.
    lateGoalCount: goals.filter(
      (goal) =>
        !goal.isWorkDone && goal.scheduledAs === 'required' && goal.delayDays > 0,
    ).length,
  }
}

const TASK_STATUS_ORDER: Record<TimelineTask['status'], number> = {
  completed: 0,
  in_progress: 1,
  pending: 2,
  cancelled: 3,
}

function scheduleTasks(
  { goal, phase, rank: ownRank }: GoalDraft,
  plan: Span | null,
  extras: GoalExtra[],
  durationMs: (hours: number) => number,
  now: Date,
): ScheduledTask[] {
  const ordered = goal.tasks
    .map((task, index) => ({
      task,
      index,
      metrics: taskMetrics(task),
      rank: Math.max(ownRank, taskRank(goal, task)),
    }))
    .sort((a, b) => {
      const statusDiff = TASK_STATUS_ORDER[a.task.status] - TASK_STATUS_ORDER[b.task.status]
      if (statusDiff !== 0) return statusDiff
      if (a.rank !== b.rank) return a.rank - b.rank
      const dueA = parseOptionalDate(a.task.due_date)?.getTime() ?? Infinity
      const dueB = parseOptionalDate(b.task.due_date)?.getTime() ?? Infinity
      if (dueA !== dueB) return dueA < dueB ? -1 : 1
      return a.index - b.index
    })

  // Tasks fill the window of their own commitment, one after another.
  const cursors = new Map<number, number>()
  if (plan) cursors.set(ownRank, plan.start.getTime())
  extras.forEach((extra) => {
    if (extra.planned) cursors.set(rankOf(extra.commitment), extra.planned.start.getTime())
  })
  return ordered.map(({ task, metrics, rank }) => {
    const firstLog = parseOptionalDate(task.first_logged_at ?? null)
    const lastLog = parseOptionalDate(task.last_logged_at ?? null)
    const isFinished =
      phase === 'done' || task.status === 'completed' || task.status === 'cancelled'

    let actual: Span | null = null
    if (firstLog) {
      const actualEnd = isFinished ? (maxDate(lastLog, firstLog) ?? firstLog) : now
      actual = { start: firstLog, end: maxDate(actualEnd, firstLog)! }
    }

    let planned: Span | null = null
    const cursor = cursors.get(rank)
    if (!isFinished && metrics.remaining > 0 && cursor !== undefined) {
      const end = cursor + durationMs(metrics.remaining)
      planned = { start: new Date(cursor), end: new Date(end) }
      cursors.set(rank, end)
    }

    const finish = isFinished
      ? task.status === 'cancelled'
        ? null
        : (lastLog ?? parseOptionalDate(task.updated_at))
      : (planned?.end ?? null)
    const dueDate = parseOptionalDate(task.due_date)
    const progress =
      task.status === 'completed' || phase === 'done'
        ? 1
        : ratio(metrics.done, metrics.remaining)

    return {
      id: task.id,
      title: task.title,
      status: task.status,
      commitment: COMMITMENTS[rank]!,
      isExtra: rank > ownRank,
      estimateHours: metrics.estimate || Math.max(0, Number(task.estimate_hours) || 0),
      doneHours: metrics.done,
      remainingHours: isFinished ? 0 : metrics.remaining,
      actualHours: Math.max(0, Number(task.actual_hours) || 0),
      progress,
      dueDate,
      actual,
      planned,
      finish,
      // Without logs a finished task's date comes from its last update, so it
      // can't show whether the task was late (same rule as for goals).
      isLate:
        task.status !== 'cancelled' &&
        !(isFinished && !lastLog) &&
        delayInDays(finish, dueDate) > 0,
      source: task,
    }
  })
}
