// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import LoginPage from '../page'

const mockPush = jest.fn()
const mockSignIn = jest.fn()
let mockSearch = ''

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockPush, replace: jest.fn() }),
  useSearchParams: () => new URLSearchParams(mockSearch),
}))
jest.mock('@/lib/auth', () => ({
  signIn: (...args: unknown[]) => mockSignIn(...args),
}))
jest.mock('@/hooks/use-toast', () => ({ toast: jest.fn() }))
jest.mock('@/components/redirect-if-authenticated', () => ({
  RedirectIfAuthenticated: ({ to }: { to: string }) => <div data-testid="redirect-to">{to}</div>,
}))

async function logIn() {
  fireEvent.change(screen.getByLabelText('メールアドレス'), {
    target: { value: 'me@example.com' },
  })
  fireEvent.change(screen.getByLabelText('パスワード'), { target: { value: 'secret' } })
  fireEvent.click(screen.getByRole('button', { name: 'ログイン' }))
  await waitFor(() => expect(mockPush).toHaveBeenCalledTimes(1))
}

describe('LoginPage', () => {
  beforeEach(() => {
    jest.clearAllMocks()
    mockSignIn.mockResolvedValue({})
    mockSearch = ''
  })

  it('goes to the dashboard after login when no page asked', async () => {
    render(<LoginPage />)

    expect(screen.getByTestId('redirect-to')).toHaveTextContent('/dashboard')
    await logIn()
    expect(mockPush).toHaveBeenCalledWith('/dashboard')
  })

  it('returns to the task page that sent the user here', async () => {
    // As on a client-side navigation from the task page: the router already
    // has the login URL's query, while the browser's URL has none yet.
    mockSearch = 'next=%2Fprojects%2Fp%2Fgoals%2Fg%2Ftasks%2Ft'
    expect(window.location.search).toBe('')

    render(<LoginPage />)

    expect(screen.getByTestId('redirect-to')).toHaveTextContent('/projects/p/goals/g/tasks/t')
    await logIn()
    expect(mockPush).toHaveBeenCalledWith('/projects/p/goals/g/tasks/t')
  })

  it('does not follow a next that leaves the site', async () => {
    mockSearch = 'next=%2F%2Fevil.example'

    render(<LoginPage />)

    await logIn()
    expect(mockPush).toHaveBeenCalledWith('/dashboard')
  })
})
