// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import type { ReactNode } from 'react';
import { AlertTriangle } from 'lucide-react';

/**
 * The names the worker is specified to send (docs/design/agent-runs.md). What
 * it sends besides them is shown under the name it came with.
 */
const LABELS: Record<string, string> = {
  base_commit: '始めたコミット',
  head_commit: '終わったコミット',
  changed_files: '変更したファイル',
  files: 'ファイル',
  insertions: '追加した行',
  deletions: '削除した行',
  source_dirty: '元のリポジトリに未コミットの変更',
  artifacts: '残したファイル',
  path: 'パス',
  exists: 'ファイルの有無',
  size_bytes: '大きさ（バイト）',
  sha256: 'SHA-256',
  duration_seconds: '所要時間（秒）',
  num_turns: '往復の数',
  models: 'モデル',
  model: 'モデル',
  input_tokens: '入力トークン',
  output_tokens: '出力トークン',
  cost_usd: '費用の見積もり（ドル）',
  permission_denials: '拒否された操作',
  tool: 'ツール',
  input: '内容',
  jobs: 'ジョブ',
  command: 'コマンド',
  exit_code: '終了コード',
  versions: '版',
  worker: 'ワーカー',
  sdk: 'SDK',
  os: 'OS',
};

/** Deeper than this, a value is shown as JSON. */
const MAX_DEPTH = 3;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function label(name: string): string {
  return Object.prototype.hasOwnProperty.call(LABELS, name) ? LABELS[name]! : name;
}

function renderValue(value: unknown, depth: number): ReactNode {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'あり' : 'なし';
  if (typeof value !== 'object') return String(value);
  if (depth >= MAX_DEPTH) {
    return <code className="break-all text-xs">{JSON.stringify(value)}</code>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return 'なし';
    return (
      <ul className="space-y-2">
        {value.map((item, index) => (
          <li key={index}>{renderValue(item, depth + 1)}</li>
        ))}
      </ul>
    );
  }
  return <Fields record={value as Record<string, unknown>} depth={depth + 1} />;
}

function Fields({ record, depth }: { record: Record<string, unknown>; depth: number }) {
  return (
    <dl className={depth > 0 ? 'space-y-1 border-l pl-3' : 'space-y-2'}>
      {Object.entries(record).map(([name, value]) => (
        <div key={name} className="grid gap-x-3 sm:grid-cols-[12rem_1fr]">
          <dt className="break-words text-muted-foreground">{label(name)}</dt>
          <dd className="min-w-0 whitespace-pre-wrap break-all">
            {renderValue(value, depth)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** The files the agent named that the worker did not find. */
export function missingArtifacts(facts: Record<string, unknown> | null): string[] {
  const artifacts = facts?.artifacts;
  if (!Array.isArray(artifacts)) return [];
  return artifacts
    .filter(isRecord)
    .filter((item) => item.exists === false && typeof item.path === 'string')
    .map((item) => item.path as string);
}

export function MissingArtifactsWarning({
  facts,
}: {
  facts: Record<string, unknown> | null;
}) {
  const missing = missingArtifacts(facts);
  if (missing.length === 0) return null;
  return (
    <div className="flex gap-2 rounded-lg border border-amber-400/50 bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0">
        <p>結果に書かれたファイルが、PC に見つかりませんでした。</p>
        <ul className="list-disc pl-5">
          {missing.map((path) => (
            <li key={path} className="break-all font-mono text-xs">
              {path}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** What the worker measured, as opposed to what the agent says. */
export function RunFactsView({ facts }: { facts: Record<string, unknown> }) {
  return (
    <div className="text-sm">
      <Fields record={facts} depth={0} />
    </div>
  );
}
