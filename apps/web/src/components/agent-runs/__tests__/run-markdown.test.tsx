// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { render, screen } from '@testing-library/react'

import { RunMarkdown } from '../run-markdown'

describe('RunMarkdown', () => {
  it('shows raw HTML as text', () => {
    const { container } = render(
      <RunMarkdown>
        {'前 <img src=x onerror="alert(1)"> 後\n\n<script>alert(1)</script>'}
      </RunMarkdown>,
    )
    expect(container.querySelector('img, script')).toBeNull()
    expect(container).toHaveTextContent('<img src=x onerror="alert(1)">')
    expect(container).toHaveTextContent('<script>alert(1)</script>')
  })

  it.each(['javascript:alert(1)', 'data:text/html,x', 'results/a.csv', '//evil.test', '/x'])(
    'does not link to %s',
    (address) => {
      const { container } = render(<RunMarkdown>{`[文字](${address})`}</RunMarkdown>)
      expect(container.querySelector('a')).toBeNull()
      expect(container).toHaveTextContent('文字')
    },
  )

  it('opens web links in a new tab without telling them where from', () => {
    render(<RunMarkdown>{'[論文](https://example.com/a)'}</RunMarkdown>)
    const link = screen.getByRole('link', { name: '論文' })
    expect(link).toHaveAttribute('href', 'https://example.com/a')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('never loads an image from the text', () => {
    const { container } = render(<RunMarkdown>{'![図1](https://evil.test/p.png)'}</RunMarkdown>)
    expect(container.querySelector('img')).toBeNull()
    expect(container).toHaveTextContent('［画像: 図1］')
  })

  it('shows tables', () => {
    render(<RunMarkdown>{'| a | b |\n|---|---|\n| 1 | 2 |'}</RunMarkdown>)
    expect(screen.getByRole('table')).toHaveTextContent('ab12')
  })
})
