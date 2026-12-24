"use client"

// React hooks
import { useState } from 'react'

// Next.js imports
import Image from 'next/image'
import Link from 'next/link'

// UI components
import { Button } from '@/components/ui/button'
import { ThemeToggle } from '@/components/theme-toggle'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

// Icons
import { NotebookPen, TrendingUp, Menu, Home, FolderOpen, Calendar, CalendarRange, Clock, History, Settings, Play, Timer, ListChecks, MoreHorizontal, ChevronDown, BarChart3, SlidersHorizontal, ListTodo, Inbox, Bot } from 'lucide-react'

// Hooks
import { useAgentRunSummary } from '@/hooks/use-agent-runs'
import { useAuth } from '@/hooks/use-auth'
import { useProposalSummary } from '@/hooks/use-proposals'

interface AppHeaderProps {
  currentPage?: 'daily-notes' | 'dashboard' | 'tasks' | 'projects' | 'weekly-report' | 'triage' | 'scheduling' | 'scheduling-daily' | 'weekly-rhythm' | 'scheduler-tuning' | 'schedule-history' | 'work-session-history' | 'timeline' | 'settings' | 'runner' | 'inbox' | 'agent-runs'
}

const NAVIGATION_ITEMS = [
  { id: 'dashboard', label: 'ダッシュボード', path: '/dashboard', icon: Home },
  { id: 'inbox', label: 'インボックス', path: '/inbox', icon: Inbox },
  { id: 'agent-runs', label: 'エージェント', path: '/agent-runs', icon: Bot },
  { id: 'runner', label: 'Runner', path: '/runner', icon: Play },
  { id: 'tasks', label: 'タスク', path: '/tasks', icon: ListTodo },
  { id: 'projects', label: 'プロジェクト', path: '/projects', icon: FolderOpen },
  { id: 'scheduling', label: 'スケジューリング', path: '/scheduling', icon: Calendar },
  { id: 'triage', label: 'トリアージ', path: '/triage', icon: ListChecks },
  { id: 'daily-notes', label: 'ノート', path: '/notes', icon: NotebookPen },
  { id: 'work-session-history', label: '作業履歴', path: '/work-session-history', icon: Timer },
  { id: 'timeline', label: 'タイムライン', path: '/timeline', icon: TrendingUp },
  { id: 'settings', label: '設定', path: '/settings', icon: Settings },
] as const

const SCHEDULING_NAVIGATION_ITEMS = [
  { id: 'scheduling', label: '概要', path: '/scheduling', icon: Calendar },
  { id: 'scheduling-daily', label: '日次計画', path: '/scheduling/daily', icon: Clock },
  { id: 'weekly-rhythm', label: '週のリズム', path: '/scheduling/rhythm', icon: CalendarRange },
  { id: 'weekly-report', label: '週間報告', path: '/scheduling/weekly-report', icon: BarChart3 },
  { id: 'scheduler-tuning', label: '調整', path: '/scheduling/tuning', icon: SlidersHorizontal },
  { id: 'schedule-history', label: 'スケジュール履歴', path: '/scheduling/history', icon: History },
] as const

const PRIMARY_NAVIGATION_IDS = new Set([
  'dashboard',
  'inbox',
  'agent-runs',
  'runner',
  'tasks',
  'projects',
  'scheduling',
  'triage',
])

const PRIMARY_NAVIGATION_ITEMS = NAVIGATION_ITEMS.filter((item) =>
  PRIMARY_NAVIGATION_IDS.has(item.id)
)

const SECONDARY_NAVIGATION_ITEMS = NAVIGATION_ITEMS.filter(
  (item) => !PRIMARY_NAVIGATION_IDS.has(item.id) && item.id !== 'settings'
)

const SCHEDULING_NAVIGATION_IDS = new Set(
  SCHEDULING_NAVIGATION_ITEMS.map((item) => item.id)
)

const MAX_BADGE_COUNT = 99

/** `label` says what is counted, for the badge's `count` items. */
function CountBadge({ count, label, className = '' }: { count: number; label: string; className?: string }) {
  if (count <= 0) return null
  return (
    <span
      role="img"
      aria-label={`${label} ${count} 件`}
      className={`inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-xs font-medium leading-none text-primary-foreground ${className}`}
    >
      {count > MAX_BADGE_COUNT ? `${MAX_BADGE_COUNT}+` : count}
    </span>
  )
}

export function AppHeader({ currentPage }: AppHeaderProps) {
  const { user, signOut } = useAuth()
  const { data: proposalSummary } = useProposalSummary({ enabled: !!user })
  const { data: runSummary } = useAgentRunSummary({ enabled: !!user })
  // What waits for the user, by navigation item. The two are never added up:
  // a proposal can wait, while a run stands still until it is answered.
  const waiting: Partial<Record<string, { count: number; label: string }>> = {
    inbox: { count: proposalSummary?.pending_count ?? 0, label: '未処理の提案' },
    'agent-runs': { count: runSummary?.waiting_count ?? 0, label: 'あなたの番の実行' },
  }
  const [isDialogOpen, setIsDialogOpen] = useState(false)

  const getPageClass = (page: string) => {
    return currentPage === page
      ? "bg-primary/10 text-primary font-medium border-b-2 border-primary rounded-none"
      : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
  }

  const isSchedulingActive = Boolean(
    currentPage && SCHEDULING_NAVIGATION_IDS.has(currentPage as typeof SCHEDULING_NAVIGATION_ITEMS[number]['id'])
  )

  return (
    <header className="bg-card/95 backdrop-blur-sm shadow-md border-b border-border/60 sticky top-0 z-50">
      <div className="mx-auto max-w-screen-2xl px-4 sm:px-6 lg:px-8">
        <div className="flex h-16 items-center justify-between gap-2 xl:gap-3">
          <div className="flex min-w-0 flex-1 items-center gap-3 overflow-hidden xl:gap-4">
            <Link
              href="/dashboard"
              aria-label="HumanCompiler ホーム（ダッシュボード）"
              title="ホーム"
              className="flex shrink-0 items-center space-x-3 rounded-lg ring-offset-background transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            >
              <Image
                src="/logo.png"
                alt="HumanCompiler Logo"
                width={32}
                height={32}
                className="rounded-lg shadow-sm"
              />
              <h1 className="hidden text-xl font-bold text-foreground bg-gradient-to-r from-primary to-accent bg-clip-text text-transparent sm:block">
                HumanCompiler
              </h1>
            </Link>
            {/* Desktop Navigation. The labels need the full width: below 2xl they
                would push the last items out of the bar, so only icons show. */}
            <nav className="hidden min-w-0 flex-1 items-center gap-1 overflow-hidden lg:flex">
              {PRIMARY_NAVIGATION_ITEMS.map((item) => {
                if (item.id === 'scheduling') {
                  return (
                    <DropdownMenu key={item.id}>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          className={`${isSchedulingActive ? "bg-primary/10 text-primary font-medium border-b-2 border-primary rounded-none" : "text-muted-foreground hover:text-foreground hover:bg-muted/50"} shrink-0 whitespace-nowrap px-2`}
                          title={item.label}
                        >
                          <item.icon className="h-4 w-4 2xl:mr-1.5" />
                          <span className="hidden 2xl:inline">{item.label}</span>
                          <ChevronDown className="ml-1 hidden h-3 w-3 2xl:inline" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-56">
                        {SCHEDULING_NAVIGATION_ITEMS.map((child) => (
                          <DropdownMenuItem
                            key={child.id}
                            asChild
                            className={currentPage === child.id ? "bg-primary/10 text-primary font-medium" : ""}
                          >
                            <Link href={child.path}>
                              <child.icon className="mr-2 h-4 w-4" />
                              {child.label}
                            </Link>
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )
                }

                return (
                  <Button
                    key={item.id}
                    variant="ghost"
                    asChild
                    className={`${getPageClass(item.id)} shrink-0 whitespace-nowrap px-2`}
                    title={item.label}
                  >
                    <Link href={item.path}>
                      {/* The label is hidden below 2xl, so the badge sits on the icon. */}
                      <span className="relative inline-flex 2xl:mr-1.5">
                        <item.icon className="h-4 w-4" />
                        {waiting[item.id] && (
                          <CountBadge {...waiting[item.id]!} className="absolute -right-2 -top-2" />
                        )}
                      </span>
                      <span className="hidden 2xl:inline">{item.label}</span>
                    </Link>
                  </Button>
                )
              })}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    className={`${SECONDARY_NAVIGATION_ITEMS.some((item) => item.id === currentPage) || currentPage === 'settings' ? "bg-primary/10 text-primary font-medium" : "text-muted-foreground hover:text-foreground hover:bg-muted/50"} shrink-0 whitespace-nowrap px-2`}
                    title="その他"
                  >
                    <MoreHorizontal className="h-4 w-4 2xl:mr-1.5" />
                    <span className="hidden 2xl:inline">その他</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-56">
                  {user?.email && (
                    <>
                      <DropdownMenuLabel className="truncate font-normal text-muted-foreground">
                        {user.email}
                      </DropdownMenuLabel>
                      <DropdownMenuSeparator />
                    </>
                  )}
                  {SECONDARY_NAVIGATION_ITEMS.map((item) => (
                    <DropdownMenuItem
                      key={item.id}
                      asChild
                      className={currentPage === item.id ? "bg-primary/10 text-primary font-medium" : ""}
                    >
                      <Link href={item.path}>
                        <item.icon className="mr-2 h-4 w-4" />
                        {item.label}
                      </Link>
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    asChild
                    className={currentPage === 'settings' ? "bg-primary/10 text-primary font-medium" : ""}
                  >
                    <Link href="/settings">
                      <Settings className="mr-2 h-4 w-4" />
                      設定
                    </Link>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </nav>

            {/* Mobile Navigation */}
            <div className="shrink-0 lg:hidden">
              <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
                <DialogTrigger asChild>
                  <Button variant="ghost" size="sm" aria-label="メニューを開く">
                    <Menu className="h-5 w-5" />
                  </Button>
                </DialogTrigger>
                <DialogContent className="max-w-sm">
                  <DialogHeader>
                    <DialogTitle className="flex items-center space-x-3">
                      <Image
                        src="/logo.png"
                        alt="HumanCompiler Logo"
                        width={24}
                        height={24}
                        className="rounded-lg"
                      />
                      <span>HumanCompiler</span>
                    </DialogTitle>
                  </DialogHeader>
                  <div className="mt-6 space-y-2">
                    {NAVIGATION_ITEMS.map((item) => {
                      if (item.id === 'scheduling') {
                        return (
                          <div key={item.id} className="space-y-1">
                            <Button
                              variant={isSchedulingActive ? "secondary" : "ghost"}
                              asChild
                              className="w-full justify-start"
                            >
                              <Link href={item.path} onClick={() => setIsDialogOpen(false)}>
                                <item.icon className="h-4 w-4 mr-3" />
                                {item.label}
                              </Link>
                            </Button>
                            <div className="ml-4 space-y-1 border-l border-border pl-3">
                              {SCHEDULING_NAVIGATION_ITEMS.map((child) => (
                                <Button
                                  key={child.id}
                                  variant={currentPage === child.id ? "secondary" : "ghost"}
                                  asChild
                                  className="w-full justify-start text-sm"
                                >
                                  <Link href={child.path} onClick={() => setIsDialogOpen(false)}>
                                    <child.icon className="h-4 w-4 mr-3" />
                                    {child.label}
                                  </Link>
                                </Button>
                              ))}
                            </div>
                          </div>
                        )
                      }

                      return (
                        <Button
                          key={item.id}
                          variant={currentPage === item.id ? "secondary" : "ghost"}
                          asChild
                          className="w-full justify-start"
                        >
                          <Link href={item.path} onClick={() => setIsDialogOpen(false)}>
                            <item.icon className="h-4 w-4 mr-3" />
                            {item.label}
                            {waiting[item.id] && (
                              <CountBadge {...waiting[item.id]!} className="ml-2" />
                            )}
                          </Link>
                        </Button>
                      )
                    })}
                  </div>
                  <div className="mt-6 border-t border-border/60 pt-4">
                    {user?.email && (
                      <p className="text-sm text-muted-foreground mb-3 truncate px-3 py-1.5 bg-muted/50 rounded-lg">
                        {user.email}
                      </p>
                    )}
                    <Button
                      variant="outline"
                      className="w-full hover:bg-destructive/10 hover:text-destructive hover:border-destructive/50"
                      onClick={signOut}
                    >
                      ログアウト
                    </Button>
                  </div>
                </DialogContent>
              </Dialog>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1 sm:gap-2 xl:gap-3">
            <ThemeToggle />
            <div className="hidden items-center gap-2 lg:flex xl:gap-3">
              <Button variant="outline" onClick={signOut} className="border-border hover:bg-destructive/10 hover:text-destructive hover:border-destructive/50 whitespace-nowrap">
                ログアウト
              </Button>
            </div>
          </div>
        </div>
      </div>
    </header>
  )
}
