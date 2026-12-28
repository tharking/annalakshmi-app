/** Default text for the one-tap "Share invitation link" sheet
 * (unified invite/assign, Dec 28 2026). The ask adapts to the
 * roles still open; meals quoted are this shelter's own, never
 * the grouped total, so the blurb never overpromises. The
 * organizer can edit the text in the OS share sheet. */
export interface InviteShareBlurbInput {
  shelterName: string;
  /** ISO date (YYYY-MM-DD) of the Signup. */
  date?: string;
  /** Meals at this shelter alone. */
  meals: number;
  hostOpen: boolean;
  deliveryOpen: boolean;
  contributorOpen: boolean;
  url: string;
}

const longDate = (value?: string): string => {
  if (!value) return 'the Signup date';
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  const d = dateOnly
    ? new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1,
      Number(dateOnly[3]))
    : new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString('en-US', {
    weekday: 'long', month: 'short', day: 'numeric', year: 'numeric',
  });
};

const joinRoles = (roles: string[]): string => (
  roles.length <= 1 ? (roles[0] ?? '')
    : roles.length === 2 ? `${roles[0]} or ${roles[1]}`
    : `${roles.slice(0, -1).join(', ')}, or ${roles[roles.length - 1]}`);

export function inviteShareBlurb(input: InviteShareBlurbInput): string {
  const {
    shelterName, date, meals, hostOpen, deliveryOpen,
    contributorOpen, url,
  } = input;
  const when = longDate(date);
  const mealWord = meals === 1 ? 'meal' : 'meals';
  const openRoles = [
    ...(hostOpen ? ['host'] : []),
    ...(contributorOpen ? ['contributor'] : []),
    ...(deliveryOpen ? ['delivery'] : []),
  ];
  if (!openRoles.length) {
    return `Namaste! Host, contributor and delivery for `
      + `${shelterName} on ${when} are covered. See other ways `
      + `to help in Annalakshmi: ${url} — Sewa Seattle`;
  }
  const ask = hostOpen
    ? `We need a host family to cook ${meals} ${mealWord} for `
      + `${shelterName} on ${when}.`
    : deliveryOpen
      ? `We need a delivery family to deliver ${meals} ${mealWord} `
        + `for ${shelterName} on ${when}.`
      : `We need contributor families to help cook ${meals} `
        + `${mealWord} for ${shelterName} on ${when}.`;
  return `Namaste! ${ask} Can you help? Sign up as `
    + `${joinRoles(openRoles)} in Annalakshmi: ${url} — Sewa Seattle`;
}
