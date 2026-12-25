// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/**
 * 区分: ゴールやタスクがプロジェクトの計画にどれだけ必須か
 * - required: 必須（タイムラインの完了見込みに含める）
 * - optional: 任意（必須の作業のあとに行う）
 * - stretch: ストレッチ（最後に、余裕があれば行う）
 */
export type Commitment = 'required' | 'optional' | 'stretch'

/** 必須なものから順に並べた区分 */
export const COMMITMENTS = ['required', 'optional', 'stretch'] as const satisfies readonly Commitment[]

export const commitmentLabels: Record<Commitment, string> = {
  required: '必須',
  optional: '任意',
  stretch: 'ストレッチ',
}
