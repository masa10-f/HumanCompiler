// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { render, screen } from '@testing-library/react'

import { GoalCard } from '../goal-card'
import { goalsApi } from '@/lib/api'
import type { Goal } from '@/types/goal'

jest.mock('@/lib/api', () => ({
  goalsApi: { getDependencies: jest.fn() },
}))

jest.mock('../goal-status-dropdown', () => ({
  GoalStatusDropdown: () => <div>status</div>,
}))

jest.mock('../goal-edit-dialog', () => ({
  GoalEditDialog: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

jest.mock('../goal-delete-dialog', () => ({
  GoalDeleteDialog: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

const goal = (id: string, title: string, dependsOn: string[] = []): Goal => ({
  id,
  title,
  description: null,
  estimate_hours: 0,
  due_date: null,
  status: 'completed',
  project_id: 'project-1',
  created_at: '2026-08-30T00:00:00Z',
  updated_at: '2026-08-30T00:00:00Z',
  dependencies: dependsOn.map((dependsOnId) => ({
    id: `${id}-${dependsOnId}`,
    goal_id: id,
    depends_on_goal_id: dependsOnId,
    created_at: '2026-08-30T00:00:00Z',
  })),
})

describe('GoalCard の依存関係', () => {
  it('一覧レスポンスの依存関係を表示し、カードごとの取得はしない', () => {
    const goals = [
      goal('goal-1', '設計'),
      goal('goal-2', '実装', ['goal-1']),
      goal('goal-3', '公開', ['goal-2', 'goal-outside']),
    ]

    // No QueryClientProvider: a query in the card would throw.
    render(
      <>
        {goals.map((item) => (
          <GoalCard key={item.id} goal={item} allGoals={goals} onNavigate={jest.fn()} />
        ))}
      </>,
    )

    expect(screen.getByText('なし')).toBeInTheDocument()
    expect(screen.getByText('1件')).toBeInTheDocument()
    expect(screen.getByText('2件')).toBeInTheDocument()
    expect(screen.getAllByText('設計')).toHaveLength(2)
    expect(screen.getAllByText('実装')).toHaveLength(2)
    expect(screen.getByText('不明')).toBeInTheDocument()
    expect(goalsApi.getDependencies).not.toHaveBeenCalled()
  })

  it('依存関係を含まないゴールは「なし」と表示する', () => {
    const withoutDependencies: Goal = { ...goal('goal-1', '設計'), dependencies: undefined }

    render(
      <GoalCard
        goal={withoutDependencies}
        allGoals={[withoutDependencies]}
        onNavigate={jest.fn()}
      />,
    )

    expect(screen.getByText('なし')).toBeInTheDocument()
  })
})
