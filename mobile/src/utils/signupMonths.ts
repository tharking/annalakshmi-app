/**
 * Signups month pager stepping (issue #79): arrows move to the
 * nearest month that has at least one Signup matching the applied
 * filters, skipping empty months. The backend months endpoint
 * supplies the matching months; when it fails the pager falls back
 * to plain calendar stepping so the user is never trapped.
 */
export interface MonthRef { y: number; m: number } // m: 0-based

export const monthKeyOf = (month: MonthRef): string =>
  `${month.y}-${String(month.m + 1).padStart(2, '0')}`;

export const monthFromKey = (key: string): MonthRef | null => {
  const match = /^(\d{4})-(\d{2})$/.exec(key);
  if (!match) return null;
  const y = Number(match[1]);
  const m = Number(match[2]) - 1;
  return m >= 0 && m <= 11 ? { y, m } : null;
};

export const stepCalendarMonth = (
  month: MonthRef, delta: number,
): MonthRef => {
  const d = new Date(month.y, month.m + delta, 1);
  return { y: d.getFullYear(), m: d.getMonth() };
};

/** Nearest matching month strictly before/after `current`, or null
 * at the first/last matching month. `months` is sorted ascending
 * YYYY-MM; current need not itself match (filter change / Today). */
export const matchingMonthTarget = (
  months: string[], current: MonthRef, delta: -1 | 1,
): MonthRef | null => {
  const key = monthKeyOf(current);
  const candidates = delta < 0
    ? months.filter((m) => m < key)
    : months.filter((m) => m > key);
  if (!candidates.length) return null;
  return monthFromKey(delta < 0
    ? candidates[candidates.length - 1] : candidates[0]);
};

/** Earliest matching month at/after `from`, or null when none.
 * Assign families lands here instead of the current month, which
 * late in a month often has few/no upcoming needs left (Kamal). */
export const firstMatchingMonth = (
  months: string[], from: MonthRef,
): MonthRef | null => {
  const key = monthKeyOf(from);
  const first = months.find((m) => m >= key);
  return first ? monthFromKey(first) : null;
};

/** True when stepping to target skips at least one calendar month,
 * which is when the pager caption explains the skip. */
export const skipsMonth = (
  current: MonthRef, target: MonthRef | null,
): boolean => {
  if (!target) return false;
  const distance = Math.abs(
    (target.y - current.y) * 12 + (target.m - current.m));
  return distance > 1;
};
