import type { SignupSection } from '../navigation/types';

/**
 * The one way a link that names a specific Signup opens it
 * (Kamal, Dec 28 2026): the Signup detail landing page, with the
 * relevant action subpage open on top when a section is given
 * (Back returns to the landing). Feed, alerts, Home, shelter,
 * history and volunteer pages all land the same way instead of
 * dropping the user in a filtered list to hunt. A linked shelter
 * resolves to its primary grouped Signup on the landing.
 */
export function openSignup(
  navigation: { navigate: (...args: never[]) => void },
  shiftId: string | number | null | undefined,
  section?: SignupSection,
) {
  if (shiftId === null || shiftId === undefined || shiftId === '') {
    return;
  }
  (navigation.navigate as (...args: unknown[]) => void)(
    'SignupDetail',
    { shiftId: String(shiftId), ...(section ? { section } : {}) });
}
