// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * @jest-environment jsdom
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';

import { projectsApi, tasksApi } from '@/lib/api';
import type { TaskWorkspaceItem } from '@/types/task';
import { TaskPickerDialog } from '../task-picker-dialog';

jest.mock('@/lib/api', () => ({
  goalsApi: { getByProject: jest.fn() },
  projectsApi: { getAll: jest.fn() },
  tasksApi: { getRecommendations: jest.fn(), getWorkspace: jest.fn() },
}));

const task: TaskWorkspaceItem = {
  id: 'task-1',
  title: 'Task one',
  description: null,
  estimate_hours: 1,
  due_date: null,
  status: 'pending',
  priority: 2,
  goal_id: 'g1',
  created_at: '2026-07-15T00:00:00Z',
  updated_at: '2026-07-15T00:00:00Z',
  project_id: 'p1',
  project_title: 'Project',
  goal_title: 'Goal',
  remaining_estimate_hours: 1,
  is_blocked: false,
  is_ready: true,
  blocking_task_ids: [],
  last_worked_at: null,
  planned_today: false,
  planned_today_unplaced: false,
};

describe('TaskPickerDialog', () => {
  it('names the priority of a task in Japanese', async () => {
    jest.mocked(projectsApi.getAll).mockResolvedValue([]);
    jest.mocked(tasksApi.getRecommendations).mockResolvedValue([
      { task, score: 80, reason: '期限超過' },
    ]);

    render(
      <QueryClientProvider client={new QueryClient()}>
        <TaskPickerDialog open onOpenChange={jest.fn()} onSelect={jest.fn()} />
      </QueryClientProvider>
    );

    expect(await screen.findByText('優先度 高')).toBeInTheDocument();
  });
});
