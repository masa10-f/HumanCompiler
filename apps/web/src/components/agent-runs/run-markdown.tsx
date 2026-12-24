// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import Markdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { sourceHref } from '@/lib/proposal-links';

const COMPONENTS: Components = {
  // Only http(s) addresses open. A path in the agent's text names a file on
  // the PC, which is not a page here.
  a: ({ href, children }) => {
    const url = href ? sourceHref(href) : null;
    return url ? (
      <a href={url} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    );
  },
  // Loading an image from an address in the text would tell its host that the
  // user reads this. The run's own figures are shown apart.
  img: ({ alt }) => <span>［画像: {alt || '説明なし'}］</span>,
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table>{children}</table>
    </div>
  ),
};

/**
 * Markdown an agent wrote. Raw HTML in it is shown as text, and no script or
 * address in it runs or loads by itself.
 */
export function RunMarkdown({ children }: { children: string }) {
  return (
    <div className="prose prose-sm max-w-none break-words dark:prose-invert">
      <Markdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
        {children}
      </Markdown>
    </div>
  );
}
