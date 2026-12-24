// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

'use client';

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function optionText(option: unknown): string | null {
  if (typeof option === 'string') return option;
  if (!isRecord(option) || typeof option.label !== 'string') return null;
  return typeof option.description === 'string' && option.description
    ? `${option.label} — ${option.description}`
    : option.label;
}

/**
 * What the agent asks, or the job it wants to run. The shape is the worker's:
 * what is not a list of questions is shown as it came.
 */
export function RunQuestionView({ question }: { question: UnknownRecord }) {
  const questions = Array.isArray(question.questions) ? question.questions : null;
  const known = questions?.filter(
    (item): item is UnknownRecord => isRecord(item) && typeof item.question === 'string'
  );
  if (!questions || known?.length !== questions.length || questions.length === 0) {
    return (
      <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded bg-muted p-3 text-xs">
        {JSON.stringify(question, null, 2)}
      </pre>
    );
  }
  return (
    <ul className="space-y-3 text-sm">
      {known.map((item, index) => {
        const options = (Array.isArray(item.options) ? item.options : [])
          .map(optionText)
          .filter((text): text is string => text !== null);
        return (
          <li key={index} className="space-y-1">
            <p className="whitespace-pre-wrap break-words font-medium">
              {item.question as string}
            </p>
            {options.length > 0 && (
              <ul className="list-disc space-y-1 pl-5">
                {options.map((text, position) => (
                  <li key={position} className="break-words">
                    {text}
                  </li>
                ))}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}
