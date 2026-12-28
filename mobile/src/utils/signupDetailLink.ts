import type { SignupSection } from '../navigation/types';

export const SIGNUP_SECTIONS: SignupSection[] = [
  'overview', 'people', 'menu', 'supplies', 'contributions',
  'invites', 'delivery', 'photos', 'post',
];

export function asSignupSection(
  value?: string | null,
): SignupSection | undefined {
  return SIGNUP_SECTIONS.includes(value as SignupSection)
    ? value as SignupSection : undefined;
}

/** Exact Signup deep link:
 *   annalakshmi://signup-detail/<shiftId>/<section?>
 *   https://<web>/signup-detail/<shiftId>?section=menu
 * Distinct from signup/<program>/<shelter> (public join links)
 * and invite/<token> (generic Signup invite links). */
export function parseSignupDetailLink(url?: string | null): {
  shiftId: string; section?: SignupSection;
} | null {
  if (!url) return null;
  const match = /signup-detail\/([^/?#]+)(?:\/([^/?#]+))?/.exec(url);
  if (!match) return null;
  const query = /[?&]section=([^&#]+)/.exec(url)?.[1];
  return {
    shiftId: decodeURIComponent(match[1]),
    section: asSignupSection(
      query ? decodeURIComponent(query) : match[2]),
  };
}

export function signupDetailFromWebUrl(): {
  shiftId: string; section?: SignupSection;
} | null {
  const loc = (globalThis as {
    location?: { pathname?: string; search?: string };
  }).location;
  if (!loc?.pathname) return null;
  return parseSignupDetailLink(loc.pathname + (loc.search ?? ''));
}
