// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import type { ReactNode } from 'react';
import type { AgentRunSpec } from '@/types/agent-run';

function Row({ label, children }: { label: string; children: ReactNode }) {
  if (children === null || children === undefined || children === '') return null;
  return (
    <div className="space-y-0.5">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="whitespace-pre-wrap break-words">{children}</dd>
    </div>
  );
}

/** All the agent is given to read, in full. */
export function RunSpecView({ spec }: { spec: AgentRunSpec }) {
  const { context } = spec;
  return (
    <dl className="space-y-3 text-sm">
      <Row label="指示">{spec.instructions}</Row>
      <Row label="問い">{spec.question}</Row>
      <Row label="方法">{spec.method}</Row>
      <Row label="支持とする条件">{spec.supports_if}</Row>
      <Row label="否定とする条件">{spec.refutes_if}</Row>
      {spec.parameters && spec.parameters.length > 0 && (
        <Row label="パラメータ">
          <ul>
            {spec.parameters.map(({ name, value }, index) => (
              <li key={index}>
                <code className="break-all text-xs">
                  {name} = {String(value)}
                </code>
              </li>
            ))}
          </ul>
        </Row>
      )}
      <Row label="プロジェクト">{context.project_title}</Row>
      <Row label="Goal">{context.goal_title}</Row>
      <Row label="タスク">{context.task_title}</Row>
      <Row label={`ノート（${context.note_markdown.length.toLocaleString('ja-JP')}文字）`}>
        {context.note_markdown.trim() ? (
          <div className="max-h-80 overflow-y-auto rounded border p-2 font-mono text-xs">
            {context.note_markdown}
          </div>
        ) : (
          '渡しません'
        )}
      </Row>
    </dl>
  );
}
