// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { runErrorMessage } from '@/lib/agent-runs';

/** Why a request about a run failed; nothing while there is no error. */
export function RunErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="whitespace-pre-wrap text-sm text-destructive">
      {runErrorMessage(error)}
    </p>
  );
}
