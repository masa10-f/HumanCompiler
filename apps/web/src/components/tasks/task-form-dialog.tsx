'use client';

import { useState } from 'react';
import { log } from '@/lib/logger';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form';
import { CommitmentFormItem } from '@/components/ui/commitment-select';
import { Input } from '@/components/ui/input';
import { NumberInput } from '@/components/ui/number-input';
import { Textarea } from '@/components/ui/textarea';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useCreateTask } from '@/hooks/use-tasks-query';
import { toast } from '@/hooks/use-toast';
import { roundToDecimals } from '@/lib/number-utils';
import { toJSTStartOfDayISOString } from '@/lib/date-utils';
import {
  TASK_ESTIMATE_HOURS_MAX,
  TASK_ESTIMATE_HOURS_MIN,
  taskCreateFormSchema,
  type TaskCreateFormData,
} from '@/lib/validations/task';

interface TaskFormDialogProps {
  goalId: string;
  children: React.ReactNode;
}

export function TaskFormDialog({ goalId, children }: TaskFormDialogProps) {
  const [open, setOpen] = useState(false);
  const createTaskMutation = useCreateTask();

  const form = useForm<TaskCreateFormData>({
    resolver: zodResolver(taskCreateFormSchema),
    defaultValues: {
      title: '',
      note: '',
      estimate_hours: 1,
      due_date: '',
      work_type: 'light_work',
      priority: 3,
      commitment: 'required',
    },
  });

  const onSubmit = async (data: TaskCreateFormData) => {
    try {
      const taskData = {
        title: data.title,
        note: data.note?.trim() ? data.note : undefined,
        estimate_hours: data.estimate_hours,
        due_date: data.due_date ? toJSTStartOfDayISOString(data.due_date) : undefined,
        work_type: data.work_type || 'light_work',
        priority: data.priority || 3,
        commitment: data.commitment,
        goal_id: goalId,
      };

      // The note is the user's own text: keep it out of the logs.
      log.component('TaskFormDialog', 'submitTask', { ...taskData, note: undefined }, { goalId });
      await createTaskMutation.mutateAsync(taskData);
      log.component('TaskFormDialog', 'taskCreated', { taskTitle: data.title }, { goalId });

      toast({
        title: 'タスクを作成しました',
        description: `「${data.title}」が正常に作成されました。`,
      });

      form.reset();
      setOpen(false);
    } catch (error) {
      log.error('Failed to create task', error, { component: 'TaskFormDialog', goalId, action: 'submitTask' });

      toast({
        title: 'エラー',
        description: 'タスクの作成に失敗しました。再試行してください。',
        variant: 'destructive',
      });
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {children}
      </DialogTrigger>
      <DialogContent className="sm:max-w-[600px] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>新規タスク作成</DialogTitle>
          <DialogDescription>
            新しいタスクの情報を入力してください。
          </DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
            <FormField
              control={form.control}
              name="title"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>タスク名 *</FormLabel>
                  <FormControl>
                    <Input
                      placeholder="タスク名を入力"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="note"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>ノート</FormLabel>
                  <FormControl>
                    <Textarea
                      placeholder="作業に必要なメモや、AIに渡す依頼文など（任意）"
                      rows={4}
                      {...field}
                    />
                  </FormControl>
                  <FormDescription>
                    タスクのノートの最初の内容になります。作成後はタスクのノートで自由に編集できます。
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="estimate_hours"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>見積時間 (時間) *</FormLabel>
                  <FormControl>
                    <NumberInput
                      step="0.01"
                      min={TASK_ESTIMATE_HOURS_MIN}
                      max={TASK_ESTIMATE_HOURS_MAX}
                      placeholder="1.00"
                      allowEmpty
                      name={field.name}
                      ref={field.ref}
                      onBlur={field.onBlur}
                      disabled={field.disabled}
                      value={field.value}
                      onValueChange={(value) =>
                        // Use proper rounding utility to avoid floating point issues
                        field.onChange(value === undefined ? undefined : roundToDecimals(value, 2))
                      }
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="due_date"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>締切日</FormLabel>
                  <FormControl>
                    <Input
                      type="date"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="work_type"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>作業種別</FormLabel>
                  <Select
                    onValueChange={field.onChange}
                    value={field.value}
                  >
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue placeholder="作業種別を選択" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value="light_work">軽作業</SelectItem>
                      <SelectItem value="study">学習</SelectItem>
                      <SelectItem value="focused_work">集中作業</SelectItem>
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="priority"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>優先度</FormLabel>
                  <Select
                    onValueChange={(value) => field.onChange(parseInt(value))}
                    value={field.value?.toString()}
                  >
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue placeholder="優先度を選択" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value="1">最高</SelectItem>
                      <SelectItem value="2">高</SelectItem>
                      <SelectItem value="3">中</SelectItem>
                      <SelectItem value="4">低</SelectItem>
                      <SelectItem value="5">最低</SelectItem>
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />
            <FormField
              control={form.control}
              name="commitment"
              render={({ field }) => (
                <CommitmentFormItem value={field.value} onChange={field.onChange} />
              )}
            />
            <div className="flex justify-end space-x-2 pt-4">
              <Button
                type="button"
                variant="outline"
                onClick={() => setOpen(false)}
                disabled={createTaskMutation.isPending}
              >
                キャンセル
              </Button>
              <Button type="submit" disabled={createTaskMutation.isPending}>
                {createTaskMutation.isPending ? '作成中...' : '作成'}
              </Button>
            </div>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
