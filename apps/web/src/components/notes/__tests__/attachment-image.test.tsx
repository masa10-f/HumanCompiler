// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

import { AttachmentImage } from '../attachment-image'

const mockResolve = jest.fn()

jest.mock('@/lib/note-images/note-attachment-urls', () => ({
  noteAttachmentUrls: { resolve: (...args: unknown[]) => mockResolve(...args) },
}))

const image = (name: string) => ({
  url: `https://storage.test/${name}`,
  thumbUrl: `https://storage.test/${name}-thumb`,
  width: 960,
  height: 480,
})

describe('AttachmentImage', () => {
  beforeEach(() => {
    mockResolve.mockReset()
  })

  it('shows the thumbnail and opens the full image', async () => {
    mockResolve.mockResolvedValue(image('a'))
    render(<AttachmentImage attachmentId="a" caption="誤差" />)
    const thumbnail = await screen.findByAltText('誤差')
    expect(thumbnail).toHaveAttribute('src', 'https://storage.test/a-thumb')
    expect(thumbnail).toHaveAttribute('width', '480')

    fireEvent.click(screen.getByTitle('クリックで拡大'))
    const dialog = await screen.findByRole('dialog', { name: '誤差' })
    expect(within(dialog).getByAltText('誤差')).toHaveAttribute('src', 'https://storage.test/a')
  })

  it('gets a new address once when the old one has expired', async () => {
    mockResolve.mockResolvedValueOnce(image('old')).mockResolvedValue(image('new'))
    render(<AttachmentImage attachmentId="a" caption="誤差" />)
    fireEvent.error(await screen.findByAltText('誤差'))
    await waitFor(() =>
      expect(screen.getByAltText('誤差')).toHaveAttribute('src', 'https://storage.test/new-thumb'),
    )
    expect(mockResolve).toHaveBeenLastCalledWith('a', { fresh: true })

    fireEvent.error(screen.getByAltText('誤差'))
    expect(await screen.findByText('画像を読み込めませんでした')).toBeInTheDocument()
    expect(mockResolve).toHaveBeenCalledTimes(2)
  })

  it('says when the image is gone', async () => {
    mockResolve.mockResolvedValue(null)
    render(<AttachmentImage attachmentId="a" caption="誤差" />)
    expect(await screen.findByText(/画像を表示できません/)).toBeInTheDocument()
  })
})
