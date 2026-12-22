import type { Offer, ServiceRecord } from '../api/types';

/**
 * History rows, grouped the way a family served them.
 *
 * A grouped Sunday (nearby shelters cooked in one go) can arrive
 * as one offer per shelter. Shown raw, that reads as several
 * separate Sundays with the meals split across rows. These
 * helpers fold offers that share a primary Sunday and date into
 * one row: shelter names joined, meals totalled once (linked
 * shelters are never double-counted), roles and statuses kept.
 * Service records from the same date and kind combine the same
 * way, with their meals added together.
 */

export interface OfferGroup {
  key: string;
  date?: string;
  /** Shelter names, primary first, each once. */
  shelterNames: string[];
  /** Grouped total when the API sends one, else the sum over the
   * distinct Sundays in the group. Undefined when unknown. */
  totalMeals?: number;
  roles: string[];
  statuses: string[];
  /** How many raw offers folded into this row. */
  offerCount: number;
}

export interface ServiceRecordGroup {
  key: string;
  date?: string;
  kind?: string;
  /** Meals across every record in the group. */
  mealsServed: number;
  shelterNames: string[];
  /** How many raw records folded into this row. */
  recordCount: number;
}

const pushUnique = (list: string[], value?: string | null) => {
  const clean = (value ?? '').trim();
  if (clean && !list.includes(clean)) list.push(clean);
};

export function groupOffers(offers: Offer[]): OfferGroup[] {
  const groups = new Map<string, OfferGroup & {
    mealByShift: Map<string, number>;
    groupedTotal?: number;
    primaryName?: string;
  }>();
  const order: string[] = [];

  for (const offer of offers) {
    const shift = offer.shift;
    const date = shift?.date ? String(shift.date) : undefined;
    const primaryId = offer.primary_shift_id
      ?? shift?.primary_shift_id
      ?? (shift?.is_linked ? undefined : shift?.id);
    // Group by primary Sunday + date. Without a primary, only the
    // same Sunday can fold together, so unrelated shelters on the
    // same date stay separate rows.
    const key = primaryId !== undefined && primaryId !== null
      ? `primary:${primaryId}|${date ?? ''}`
      : `shift:${shift?.id ?? offer.id}|${date ?? ''}`;
    let group = groups.get(key);
    if (!group) {
      group = {
        key, date, shelterNames: [], roles: [], statuses: [],
        offerCount: 0, mealByShift: new Map(),
      };
      groups.set(key, group);
      order.push(key);
    }
    group.offerCount += 1;
    pushUnique(group.roles, offer.role);
    pushUnique(group.statuses, offer.status);
    if (!shift) continue;

    // Primary shelter first, then its linked shelters, then any
    // shelter named by a folded-in linked offer.
    const isPrimary = shift.is_primary
      || (primaryId !== undefined && primaryId !== null
        && String(shift.id) === String(primaryId));
    const ownName = shift.shelter?.name ?? shift.shelter_name;
    if (isPrimary && ownName) group.primaryName = ownName;
    if (isPrimary || !shift.primary_shift_id) {
      pushUnique(group.shelterNames, ownName);
    }
    for (const linked of shift.linked_shifts ?? []) {
      pushUnique(group.shelterNames, linked.name);
      if (linked.meals_needed) {
        group.mealByShift.set(String(linked.shift_id), linked.meals_needed);
      }
    }
    pushUnique(group.shelterNames, ownName);

    if (shift.total_meals) {
      // The grouped total already covers every linked shelter;
      // keep the largest one sent and never add rows on top of it.
      group.groupedTotal = Math.max(group.groupedTotal ?? 0, shift.total_meals);
    }
    if (shift.meals_needed) {
      group.mealByShift.set(String(shift.id), shift.meals_needed);
    }
  }

  return order.map((key) => {
    const group = groups.get(key)!;
    const summed = [...group.mealByShift.values()]
      .reduce((sum, meals) => sum + meals, 0);
    return {
      key: group.key,
      date: group.date,
      shelterNames: group.primaryName
        ? [group.primaryName,
          ...group.shelterNames.filter((n) => n !== group.primaryName)]
        : group.shelterNames,
      totalMeals: group.groupedTotal ?? (summed > 0 ? summed : undefined),
      roles: group.roles,
      statuses: group.statuses,
      offerCount: group.offerCount,
    };
  });
}

export function groupServiceRecords(
  records: ServiceRecord[],
): ServiceRecordGroup[] {
  const groups = new Map<string, ServiceRecordGroup>();
  const order: string[] = [];
  for (const record of records) {
    const date = record.service_date
      ? String(record.service_date) : undefined;
    const kind = (record.kind ?? '').trim() || undefined;
    const key = `${date ?? ''}|${(kind ?? '').toLowerCase()}`;
    let group = groups.get(key);
    if (!group) {
      group = {
        key, date, kind, mealsServed: 0, shelterNames: [], recordCount: 0,
      };
      groups.set(key, group);
      order.push(key);
    }
    group.recordCount += 1;
    group.mealsServed += record.meals_served ?? 0;
    pushUnique(group.shelterNames, record.shelter_name);
  }
  return order.map((key) => groups.get(key)!);
}
