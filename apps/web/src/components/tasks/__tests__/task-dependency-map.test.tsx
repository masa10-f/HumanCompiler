// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * @jest-environment jsdom
 */

import { render, screen } from '@testing-library/react'

jest.mock('d3-selection', () => ({
  select: jest.fn(() => ({ call: jest.fn(), on: jest.fn() })),
}))
jest.mock('d3-zoom', () => ({
  zoom: jest.fn(() => ({ scaleExtent: jest.fn().mockReturnThis(), on: jest.fn().mockReturnThis() })),
  zoomIdentity: {
    translate: jest.fn().mockReturnThis(),
    scale: jest.fn().mockReturnThis(),
    toString: () => '',
  },
}))

import { TaskDependencyMap } from '../task-dependency-map'

describe('TaskDependencyMap', () => {
  it('asks for narrower filters instead of silently truncating a large graph', () => {
    render(
      <TaskDependencyMap
        graph={{
          nodes: [],
          edges: [],
          total: 201,
          node_count: 214,
          exceeds_limit: true,
          limit: 200,
        }}
        isLoading={false}
        isError={false}
        selectedTaskId={null}
        onSelectTask={jest.fn()}
      />,
    )

    expect(screen.getByText('表示対象が多すぎます')).toBeInTheDocument()
    expect(screen.getByText(/214 件あります/)).toBeInTheDocument()
    expect(screen.getByText(/200 件以下/)).toBeInTheDocument()
  })

  it('names the priority of a task in Japanese', () => {
    render(
      <TaskDependencyMap
        graph={{
          nodes: [{
            id: 'task-1',
            title: 'Task one',
            status: 'pending',
            project_id: 'p1',
            project_title: 'Project',
            goal_id: 'g1',
            goal_title: 'Goal',
            priority: 2,
            due_date: null,
            is_context: false,
          }],
          edges: [],
          total: 1,
          node_count: 1,
          exceeds_limit: false,
          limit: 200,
        }}
        isLoading={false}
        isError={false}
        selectedTaskId={null}
        onSelectTask={jest.fn()}
      />,
    )

    expect(screen.getByText('優先度 高')).toBeInTheDocument()
  })
})
