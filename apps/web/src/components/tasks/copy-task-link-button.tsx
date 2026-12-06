// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client'

import { Link2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useToast } from '@/hooks/use-toast'
import { log } from '@/lib/logger'
import { taskPagePath } from '@/lib/tasks/task-paths'

interface CopyTaskLinkButtonProps {
  projectId: string
  goalId: string
  taskId: string
  className?: string
}

/** The full URL of a task's page on the site the user is on. */
export function taskPageUrl(
  origin: string,
  projectId: string,
  goalId: string,
  taskId: string,
): string {
  return new URL(taskPagePath(projectId, goalId, taskId), origin).toString()
}

/**
 * Copies the URL of the task's page, to paste into a calendar, a chat or
 * another app and come back to the task in one click. The page is the user's
 * own: opening the link asks for a login, as every other page does.
 */
export function CopyTaskLinkButton({
  projectId,
  goalId,
  taskId,
  className,
}: CopyTaskLinkButtonProps) {
  const { toast } = useToast()

  const copy = async () => {
    const url = taskPageUrl(window.location.origin, projectId, goalId, taskId)
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard API is not available')
      }
      await navigator.clipboard.writeText(url)
      toast({
        title: 'リンクをコピーしました',
        description: 'ログインしたあなただけが開けるリンクです。',
      })
    } catch (error) {
      log.error('Failed to copy task link', error, {
        component: 'CopyTaskLinkButton',
        taskId,
      })
      // Show the link itself, so it can still be copied by hand.
      toast({
        title: 'リンクをコピーできませんでした',
        description: url,
        variant: 'destructive',
      })
    }
  }

  return (
    <Button type="button" size="sm" variant="outline" className={className} onClick={copy}>
      <Link2 className="mr-2 h-4 w-4" />
      リンクをコピー
    </Button>
  )
}
