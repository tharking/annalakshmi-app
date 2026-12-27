import { Platform } from 'react-native';

/** Parse a generic invite link (Phase 4) into its token.
 * Accepts the app deep link and the web path, with or without
 * a host/origin:
 *   annalakshmi://invite/<token>
 *   https://<host>/invite/<token>
 *   /invite/<token>
 * Returns undefined for anything else. The token is a bearer
 * credential: keep it in memory/secure storage, never log it. */
export function parseInviteToken(url?: string | null): string | undefined {
  if (!url) return undefined;
  const path = url.split(/[?#]/)[0];
  const parts = path.split('/').filter(Boolean)
    .map((part) => {
      try { return decodeURIComponent(part); } catch { return part; }
    });
  const at = parts.indexOf('invite');
  const token = at >= 0 ? parts[at + 1] : undefined;
  return token && token.length <= 200 ? token : undefined;
}

/** Invite token in the current web URL, if any. */
export function inviteTokenFromWebUrl(): string | undefined {
  if (Platform.OS !== 'web') return undefined;
  const loc = (globalThis as {
    location?: { pathname: string };
  }).location;
  return loc ? parseInviteToken(loc.pathname) : undefined;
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
