// Pure Sewa Feed / shelter-issues logic: no React Native imports,
// so scripts/test-sewa-feed.mjs can exercise it directly.

/** Merge a cursor page into what is already shown, dropping any
 * row whose id is already present (a refresh racing a load-more,
 * or a cursor page overlapping the previous one, must never
 * duplicate a card). Existing rows win: their local optimistic
 * state (heart toggles) is newer than the page copy. */
export function mergeFeedPage<T extends { id: string | number }>(
  existing: T[], page: T[],
): T[] {
  const seen = new Set(existing.map((row) => String(row.id)));
  const fresh = page.filter((row) => !seen.has(String(row.id)));
  return fresh.length ? [...existing, ...fresh] : existing;
}

/** Optimistic heart toggle: flip hearted_by_me and move the count
 * by one in the same direction, never below zero. Rollback is
 * toggling the result again, so callers keep the original row. */
export function toggleHeart<T extends {
  heart_count: number; hearted_by_me: boolean;
}>(event: T): T {
  const hearted = !event.hearted_by_me;
  return {
    ...event,
    hearted_by_me: hearted,
    heart_count: Math.max(0, event.heart_count + (hearted ? 1 : -1)),
  };
}

/** "just now" / "5m ago" / "3h ago" / "2d ago", then a plain date.
 * Future timestamps (clock skew) read as "just now", never negative. */
export function relativeTime(iso: string, now = Date.now()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const seconds = Math.floor((now - then) / 1000);
  if (seconds < 60) return 'just now';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return new Date(then).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric',
    ...(new Date(then).getFullYear() === new Date(now).getFullYear()
      ? {} : { year: 'numeric' as const }),
  });
}

export type ShelterIssueGroup = 'attention' | 'on_track' | 'closed';

/** One shelter's group on the Shelter issues screen: closed wins
 * over issues (a closed shelter's open work is the reopen, listed
 * under Closed), any issue line means needs attention. */
export function shelterIssueGroup(
  isActive: boolean | undefined, issueCount: number,
): ShelterIssueGroup {
  if (isActive === false) return 'closed';
  return issueCount > 0 ? 'attention' : 'on_track';
}

/** Display name for a feed person: their name when the API sends
 * one, else their family, else a plain fallback. */
export function feedPersonName(person: {
  name?: string | null; family_name?: string | null;
} | null | undefined): string {
  return person?.name?.trim() || person?.family_name?.trim()
    || 'Sewa family';
}
