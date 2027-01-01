/**
 * Parse an API date value for display.
 *
 * Date-only values ("2026-12-27") are calendar dates, not instants:
 * `new Date("2026-12-27")` is UTC midnight, which renders as the
 * previous day (Saturday) in Pacific time. Parse the components as a
 * local date so a Sunday service always displays as Sunday.
 * Full ISO datetimes keep their instant semantics.
 */
export function parseApiDate(value: string): Date {
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) {
    return new Date(
      Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3]),
    );
  }
  return new Date(value);
}

/** Today as a local YYYY-MM-DD string (never UTC-shifted). */
export function localTodayISO(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function formatDate(value?: string): string {
  if (!value) return 'Date to be confirmed';
  const d = parseApiDate(value);
  return Number.isNaN(d.getTime()) ? value
    : d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
}
/** Why a typed Signup date cannot be added, or undefined. */
export function signupDateError(
  value: string, now = new Date(),
): string | undefined {
  const date = value.trim();
  // The round trip refuses days that do not exist, like 2027-02-30.
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)
    || localTodayISO(parseApiDate(date)) !== date) {
    return 'Enter the Signup date as YYYY-MM-DD, like 2027-01-10.';
  }
  return date < localTodayISO(now)
    ? 'That date has passed. Pick today or later.' : undefined;
}

/** The typed date in words, so a wrong weekday shows before saving.
 * Another weekday is allowed: a shelter can have a special day. */
export function signupDateHint(
  value: string, now = new Date(),
): string | undefined {
  if (signupDateError(value, now)) return undefined;
  const shown = formatDate(value.trim());
  return parseApiDate(value.trim()).getDay() === 0 ? shown
    : `${shown}. Signups are usually on Sundays.`;
}

/** The next Sunday after today that has no Signup yet. */
export function nextFreeSunday(taken: string[], now = new Date()): string {
  const day = new Date(now.getFullYear(), now.getMonth(),
    now.getDate() + 7 - now.getDay());
  while (taken.includes(localTodayISO(day))) day.setDate(day.getDate() + 7);
  return localTodayISO(day);
}

export function formatTime(value?: string): string {
  if (!value) return '';
  // Accept "17:30:00" or a full ISO datetime.
  const d = value.includes('T') ? new Date(value) : new Date(`1970-01-01T${value}`);
  return Number.isNaN(d.getTime()) ? value
    : d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}
/** Loose phone check; the backend is the authority and sends the WhatsApp code. */
export function looksLikePhone(phone: string): boolean {
  return phone.replace(/[^\d]/g, '').length >= 10;
}
