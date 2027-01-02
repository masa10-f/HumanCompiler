// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { triageReasonLabel } from '../triage-reason-label';

describe('triageReasonLabel', () => {
  it.each([
    ['priority_1', '優先度 最高'],
    ['priority_5', '優先度 最低'],
    ['priority_9', '優先度 9'],
    ['overdue', 'overdue'],
  ])('shows %s as %s', (code, label) => {
    expect(triageReasonLabel(code)).toBe(label);
  });
});
