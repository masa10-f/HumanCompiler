'use client'

import { Suspense, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { signIn } from '@/lib/auth'
import { toast } from '@/hooks/use-toast'
import { Loader2 } from 'lucide-react'
import Image from 'next/image'
import { RedirectIfAuthenticated } from '@/components/redirect-if-authenticated'
import { afterLoginPath } from '@/lib/login-redirect'

/** The login screen without its form: shown until the URL's query is known. */
function LoginBackdrop() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100 dark:from-gray-900 dark:to-gray-800" />
  )
}

export default function LoginPage() {
  // useSearchParams needs a Suspense boundary to prerender the page.
  return (
    <Suspense fallback={<LoginBackdrop />}>
      <LoginForm />
    </Suspense>
  )
}

function LoginForm() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const router = useRouter()
  // The page that sent the user here (its `next`), else the dashboard. Read
  // from the router, not window.location: on a client-side navigation to this
  // page, the browser's URL is still the previous page's while this renders.
  const nextPath = afterLoginPath(useSearchParams().toString())

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (!email || !password) {
      toast({
        title: 'エラー',
        description: 'メールアドレスとパスワードを入力してください。',
        variant: 'destructive',
      })
      return
    }

    try {
      setLoading(true)
      await signIn(email, password)
      router.push(nextPath)
    } catch (error: unknown) {
      toast({
        title: 'ログインに失敗しました',
        description: error instanceof Error ? error.message : 'ログインに失敗しました',
        variant: 'destructive',
      })
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-50 to-indigo-100 dark:from-gray-900 dark:to-gray-800 p-4">
      <RedirectIfAuthenticated to={nextPath} />
      <Card className="w-full max-w-md">
        <CardHeader className="text-center">
          <div className="flex justify-center mb-4">
            <Image
              src="/logo.png"
              alt="HumanCompiler Logo"
              width={64}
              height={64}
              className="rounded-2xl"
            />
          </div>
          <CardTitle className="text-2xl">ログイン</CardTitle>
          <CardDescription>
            HumanCompilerアカウントにログインしてください
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="email">メールアドレス</Label>
              <Input
                id="email"
                type="email"
                placeholder="your-email@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">パスワード</Label>
              <Input
                id="password"
                type="password"
                placeholder="パスワードを入力"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <Button type="submit" className="w-full" disabled={loading}>
              {loading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              ログイン
            </Button>
          </form>

          <div className="mt-6 text-center space-y-2">
            <p className="text-sm text-gray-600 dark:text-gray-400">
              アカウントをお持ちでない方は{' '}
              <Link href="/signup" className="text-blue-600 hover:underline">
                こちらから登録
              </Link>
            </p>
            <p className="text-sm">
              <Link href="/login" className="text-blue-600 hover:underline">
                パスワードを忘れた方
              </Link>
            </p>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
