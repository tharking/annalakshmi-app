import { Platform } from 'react-native';

/** Parse a signup link path (web https or app scheme) into the
 * program/shelter it carries. Accepts:
 *   /signup/<program>/<shelter>   /signup/<program>
 *   /signup/<shelter> (legacy, one segment: caller resolves)
 * Query params program/program_slug/shelter/shelter_slug win. */
export function parseSignupPath(
  pathname: string, search = '',
): { programSlug?: string; shelterSlug?: string } {
  const params = new URLSearchParams(
    search.startsWith('?') ? search.slice(1) : search);
  const parts = pathname.split('/').filter(Boolean)
    .map((p) => decodeURIComponent(p));
  const at = parts.indexOf('signup');
  const rest = at >= 0 ? parts.slice(at + 1) : [];
  return {
    programSlug: params.get('program') ?? params.get('program_slug')
      ?? rest[0] ?? undefined,
    shelterSlug: params.get('shelter') ?? params.get('shelter_slug')
      ?? rest[1] ?? undefined,
  };
}

/** The signup target in the current web URL, if any. */
export function signupFromWebUrl():
  { programSlug?: string; shelterSlug?: string } {
  if (Platform.OS !== 'web') return {};
  const loc = (globalThis as {
    location?: { pathname: string; search: string };
  }).location;
  if (!loc || !loc.pathname.includes('signup')) return {};
  return parseSignupPath(loc.pathname, loc.search);
}

/** Absolute signup link to share. Never relative: a relative path
 * pasted into WhatsApp goes nowhere. Prefers the API's signup_url,
 * else this web origin, else the public staging origin is NOT
 * guessed: the caller still gets a full https link from origin. */
export function absoluteSignupUrl(
  signupUrl: string | undefined | null, programSlug?: string,
): string {
  if (signupUrl && /^https?:\/\//.test(signupUrl)) return signupUrl;
  const origin = Platform.OS === 'web'
    ? (globalThis as { location?: { origin: string } }).location?.origin
    : undefined;
  const path = signupUrl?.startsWith('/')
    ? signupUrl : `/signup/${programSlug ?? 'sewa-annalakshmi'}`;
  return origin ? `${origin}${path}` : `https://annalakshmi.app${path}`;
}
