/**
 * The one way a link that names a specific Signup opens it
 * (Kamal, Dec 28 2026): Signups tab, that Signup's month, card
 * expanded and highlighted, scrolled into view. Feed, alerts,
 * Home, shelter, history and volunteer pages all land the same
 * way instead of dropping the user in a filtered list to hunt.
 * A linked shelter resolves to its primary card in ShiftsScreen.
 */
export function openSignup(
  navigation: { navigate: (...args: never[]) => void },
  shiftId: string | number | null | undefined,
  date?: string | null,
  from?: string,
) {
  if (shiftId === null || shiftId === undefined || shiftId === '') {
    return;
  }
  (navigation.navigate as (...args: unknown[]) => void)('Tabs', {
    screen: 'Shifts',
    params: {
      shiftId: String(shiftId),
      ...(date ? { date: String(date).slice(0, 10) } : {}),
      ...(from ? { from } : {}),
      resetAt: Date.now(),
    },
  });
}
