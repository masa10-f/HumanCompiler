// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { afterLoginPath, loginPath, safeReturnPath } from '../login-redirect'

describe('login redirect', () => {
  it('asks the login page to come back to a page of this site', () => {
    expect(loginPath('/projects/p/goals/g/tasks/t')).toBe(
      '/login?next=%2Fprojects%2Fp%2Fgoals%2Fg%2Ftasks%2Ft',
    )
    expect(afterLoginPath('?next=%2Fprojects%2Fp%2Fgoals%2Fg%2Ftasks%2Ft')).toBe(
      '/projects/p/goals/g/tasks/t',
    )
  })

  it('keeps the query of the page to come back to', () => {
    const path = '/runner?taskId=t&x=1'
    expect(afterLoginPath(loginPath(path).slice('/login'.length))).toBe(path)
  })

  it('goes to the dashboard when no page asked', () => {
    expect(loginPath()).toBe('/login')
    expect(afterLoginPath('')).toBe('/dashboard')
  })

  it.each([
    'https://evil.example/',
    '//evil.example/',
    '/\\evil.example/',
    '/\t/evil.example/',
    'javascript:alert(1)',
    'projects/p',
    '/login',
    '/login?next=%2Fdashboard',
    '/signup',
  ])('refuses %j as a page to come back to', (value) => {
    expect(safeReturnPath(value)).toBeNull()
    expect(afterLoginPath(`?next=${encodeURIComponent(value)}`)).toBe('/dashboard')
    expect(loginPath(value)).toBe('/login')
  })
})
