// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

import { useCallback, useEffect, useRef } from 'react';
import { NodeViewWrapper, type NodeViewProps } from '@tiptap/react';
import { Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { AttachmentImage } from './attachment-image';

const CAPTION_MAX_LENGTH = 500;

// Attachments whose caption field takes the focus when their node appears:
// the editor asks for it right after inserting an uploaded image.
const captionFocusRequests = new Set<string>();

export function requestCaptionFocus(attachmentId: string): void {
  captionFocusRequests.add(attachmentId);
}

/**
 * An attached image in a note: the thumbnail, loaded when it scrolls into
 * view, which opens the full preview when clicked. While the note is being
 * edited the caption is a text field under it.
 */
export function NoteImageView({
  node,
  editor,
  selected,
  updateAttributes,
  deleteNode,
  getPos,
}: NodeViewProps) {
  const attachmentId = node.attrs.attachmentId as string | null;
  const caption = (node.attrs.alt as string | null) ?? '';
  const editable = editor.isEditable;

  const captionInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editable && attachmentId && captionFocusRequests.delete(attachmentId)) {
      captionInput.current?.focus();
    }
  }, [editable, attachmentId]);

  // Enter in the caption goes on writing below the image.
  const leaveCaption = useCallback(() => {
    const position = getPos();
    if (typeof position !== 'number') {
      editor.commands.focus();
      return;
    }
    const after = position + node.nodeSize;
    if (after >= editor.state.doc.content.size) {
      // The image ends the note: there is no line below it yet.
      editor.chain().insertContentAt(after, { type: 'paragraph' }).focus(after + 1).run();
    } else {
      editor.chain().focus(after).run();
    }
  }, [editor, getPos, node.nodeSize]);

  return (
    <NodeViewWrapper
      as="figure"
      className={cn(
        'note-image group/note-image relative my-4 w-fit max-w-full',
        editable && selected && 'rounded-md outline outline-2 outline-offset-2 outline-blue-500'
      )}
      data-attachment-id={attachmentId ?? undefined}
    >
      <AttachmentImage attachmentId={attachmentId} caption={caption} />

      {editable ? (
        <>
          <input
            ref={captionInput}
            type="text"
            value={caption}
            maxLength={CAPTION_MAX_LENGTH}
            placeholder="キャプション（この画像が示す内容）"
            aria-label="画像のキャプション"
            className="mt-2 block w-full min-w-48 rounded-md border border-gray-200 bg-white px-2 py-1 text-sm text-gray-700 placeholder:text-gray-400 focus:border-blue-500 focus:outline-none dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200"
            onChange={(event) => updateAttributes({ alt: event.target.value })}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                event.preventDefault();
                leaveCaption();
              }
            }}
          />
          {caption.trim() === '' && (
            <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
              キャプションがないと、検索やエージェントにはこの画像の内容が伝わりません。
            </p>
          )}
          <button
            type="button"
            className="absolute right-1 top-1 rounded-md border border-gray-200 bg-white/90 p-1 text-gray-600 opacity-0 shadow-sm transition-opacity hover:text-red-600 focus:opacity-100 group-hover/note-image:opacity-100 dark:border-gray-700 dark:bg-gray-900/90 dark:text-gray-300"
            onClick={() => deleteNode()}
            title="画像をノートから外す"
            aria-label="画像をノートから外す"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </>
      ) : (
        caption && (
          <figcaption className="mt-1 text-sm text-gray-600 dark:text-gray-400">
            {caption}
          </figcaption>
        )
      )}

    </NodeViewWrapper>
  );
}
