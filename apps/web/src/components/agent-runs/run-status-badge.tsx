// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { Badge, type BadgeProps } from '@/components/ui/badge';
import { RUN_STATUS_LABELS } from '@/lib/agent-runs';
import type { AgentRunStatus } from '@/types/agent-run';

const VARIANTS: Record<AgentRunStatus, BadgeProps['variant']> = {
  queued: 'outline',
  running: 'info',
  waiting_job: 'info',
  needs_input: 'warning',
  review: 'warning',
  failed: 'destructive',
  interrupted: 'destructive',
  done: 'success',
  cancelled: 'secondary',
};

export function RunStatusBadge({
  status,
  className,
}: {
  status: AgentRunStatus;
  className?: string;
}) {
  return (
    <Badge variant={VARIANTS[status]} className={className}>
      {RUN_STATUS_LABELS[status]}
    </Badge>
  );
}
