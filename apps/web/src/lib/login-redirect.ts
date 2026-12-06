// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
//
// This file is part of HumanCompiler.
// For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

/** The query parameter of /login that names where to go once signed in. */
export const LOGIN_NEXT_PARAM = 'next';

/** Where a signed-in user goes when no page asked for them. */
export const DEFAULT_AFTER_LOGIN_PATH = '/dashboard';

/**
 * The login page, asked to come back to `returnTo` once the user is signed in,
 * so a copied link to a page still opens that page after a login.
 */
export function loginPath(returnTo?: string): string {
  const safe = safeReturnPath(returnTo);
  return safe ? `/login?${LOGIN_NEXT_PARAM}=${encodeURIComponent(safe)}` : '/login';
}

/**
 * `value` if it is a path on this site to return to after login; otherwise
 * null. Anything that could leave the site (`//host`, `/\host`, a scheme) is
 * refused, so the parameter cannot send a user elsewhere after they sign in.
 */
export function safeReturnPath(value: string | null | undefined): string | null {
  if (!value || !value.startsWith('/')) return null;
  if (value.startsWith('//') || value.includes('\\')) return null;
  // Control characters (a tab or newline is dropped by URL parsers, which can
  // turn "/\t/host" into "//host").
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f]/.test(value)) return null;
  const path = value.split(/[?#]/, 1)[0];
  // Coming back to the login or signup page would only ask again.
  if (path === '/login' || path === '/signup') return null;
  return value;
}

/** Where the login page sends the user once signed in, from its own URL. */
export function afterLoginPath(search: string): string {
  const next = new URLSearchParams(search).get(LOGIN_NEXT_PARAM);
  return safeReturnPath(next) ?? DEFAULT_AFTER_LOGIN_PATH;
}
