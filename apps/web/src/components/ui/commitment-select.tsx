// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client'

import {
  FormControl,
  FormDescription,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { COMMITMENTS, commitmentLabels, type Commitment } from '@/types/commitment'

/** Body of a form field that picks a goal's or task's commitment. */
export function CommitmentFormItem({
  value,
  onChange,
}: {
  value: Commitment | undefined
  onChange: (value: Commitment) => void
}) {
  return (
    <FormItem>
      <FormLabel>区分</FormLabel>
      <Select value={value} onValueChange={(next) => onChange(next as Commitment)}>
        <FormControl>
          <SelectTrigger>
            <SelectValue placeholder="区分を選択" />
          </SelectTrigger>
        </FormControl>
        <SelectContent>
          {COMMITMENTS.map((commitment) => (
            <SelectItem key={commitment} value={commitment}>
              {commitmentLabels[commitment]}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <FormDescription>
        任意とストレッチは、タイムラインの完了見込みに含めません。
      </FormDescription>
      <FormMessage />
    </FormItem>
  )
}
