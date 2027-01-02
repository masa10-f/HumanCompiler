// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { taskPriorityLabels } from '@/types/task';

/** Reason codes are stored as data, so the priority one (`priority_2`) is named here. */
export function triageReasonLabel(code: string): string {
  const priority = code.match(/^priority_(\d+)$/)?.[1];
  return priority ? `優先度 ${taskPriorityLabels[Number(priority)] ?? priority}` : code;
}
