import type { SignupSection } from '../navigation/types';

export const SIGNUP_SECTIONS: SignupSection[] = [
  'overview', 'people', 'shelters', 'menu', 'supplies',
  'contributions', 'invites', 'cooking', 'delivery', 'photos',
  'post', 'wrapup', 'substitute',
];

/** Plain action words links may carry (push/inbox payloads,
 * WhatsApp/share URLs, older app versions) -> canonical section.
 * A link naming an action lands on the Signup detail with that
 * action page on top; Back returns to the detail (Kamal,
 * Jan 1 2027). */
const SECTION_ALIASES: Record<string, SignupSection> = {
  host: 'people', team: 'people', roles: 'people',
  shelter: 'shelters',
  invite: 'invites',
  pickup: 'cooking',
  pics: 'photos', pictures: 'photos',
  thankyou: 'post', 'thank-you': 'post', thank_you: 'post',
  complete: 'wrapup', 'wrap-up': 'wrapup',
};

export function asSignupSection(
  value?: string | null,
): SignupSection | undefined {
  if (!value) return undefined;
  const key = value.toLowerCase();
  if (SIGNUP_SECTIONS.includes(key as SignupSection)) {
    return key as SignupSection;
  }
  return SECTION_ALIASES[key];
}

/** Exact Signup deep link:
 *   annalakshmi://signup-detail/<shiftId>/<section?>
 *   https://<web>/signup-detail/<shiftId>?section=menu
 * Legacy action link https://<web>/thank-you-post/<shiftId>
 * resolves to the same landing with section=post on top, never
 * the editor alone. Distinct from signup/<program>/<shelter>
 * (public join links) and invite/<token> (generic Signup
 * invite links). */
export function parseSignupDetailLink(url?: string | null): {
  shiftId: string; section?: SignupSection;
} | null {
  if (!url) return null;
  const legacyPost = /thank-you-post\/([^/?#]+)/.exec(url);
  if (legacyPost) {
    return {
      shiftId: decodeURIComponent(legacyPost[1]), section: 'post',
    };
  }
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
