import { Platform } from 'react-native';

/** Invite links come in two kinds and must never be confused:
 *   Signup invite:  annalakshmi://invite/<token>
 *                   https://<host>/invite/<token>
 *   Family invite:  annalakshmi://invite/family/<token>
 *                   https://<host>/invite/family/<token>
 * Tokens are bearer credentials: keep them in memory/secure
 * storage, never log them. */

function pathParts(url?: string | null): string[] {
  if (!url) return [];
  return url.split(/[?#]/)[0].split('/').filter(Boolean)
    .map((part) => {
      try { return decodeURIComponent(part); } catch { return part; }
    });
}

const usable = (token?: string): string | undefined =>
  (token && token.length <= 200 ? token : undefined);

/** Parse a generic Signup invite link into its token. A family
 * invite link returns undefined here (its token is not a Signup
 * token); use parseFamilyInviteToken for those. */
export function parseInviteToken(url?: string | null): string | undefined {
  const parts = pathParts(url);
  const at = parts.indexOf('invite');
  if (at < 0 || parts[at + 1] === 'family') return undefined;
  return usable(parts[at + 1]);
}

/** Parse a family-group invite link into its token. Also accepts
 * a bare token pasted into the "I have an invite link" field. */
export function parseFamilyInviteToken(
  url?: string | null,
): string | undefined {
  const parts = pathParts(url);
  const at = parts.indexOf('invite');
  if (at >= 0 && parts[at + 1] === 'family') {
    return usable(parts[at + 2]);
  }
  const bare = url?.trim();
  return bare && !/[\s/]/.test(bare) ? usable(bare) : undefined;
}

function webPathname(): string | undefined {
  if (Platform.OS !== 'web') return undefined;
  return (globalThis as { location?: { pathname: string } })
    .location?.pathname;
}

/** Signup invite token in the current web URL, if any. */
export function inviteTokenFromWebUrl(): string | undefined {
  const pathname = webPathname();
  return pathname ? parseInviteToken(pathname) : undefined;
}

/** Family invite token in the current web URL, if any. */
export function familyInviteTokenFromWebUrl(): string | undefined {
  const pathname = webPathname();
  return pathname ? parseFamilyInviteToken(pathname) : undefined;
}

export const INVITE_ROLE_LABELS: Record<string, string> = {
  any: 'Any open role',
  host: 'Host',
  cook: 'Host',
  contributor: 'Contributor',
  delivery: 'Delivery',
  host_delivery: 'Host + delivery',
  cook_delivery: 'Host + delivery',
};

export const inviteRoleLabel = (role?: string | null): string =>
  INVITE_ROLE_LABELS[role ?? ''] ?? role ?? '';
