import type { SignupSection } from '../navigation/types';

/**
 * The one way a link that names a specific Signup opens it
 * (Kamal, Dec 28 2026): the Signup detail landing page, with the
 * relevant action subpage open on top when a section is given
 * (Back and Complete/Done return to the landing, never to the
 * listing the user came from). Every Signup listing (Home,
 * Feed, Signups, available/open, service history, shelter
 * history/Signups, notifications) and every action tap inside
 * one (host/menu/shelter/delivery/pics/thank-you/complete/
 * invite) goes through here; a CI guard
 * (scripts/test-signup-navigation.mjs) fails on a direct
 * navigate to an action screen outside the detail/action
 * screens themselves. Feed, alerts, Home, shelter,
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
