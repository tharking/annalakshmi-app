/** Pure menu/address display decisions (#72), import-free for Node tests. */

export function capMenuNames(names: string[] | undefined, max = 4): string {
  const clean = (names ?? []).map((n) => n.trim()).filter(Boolean);
  if (clean.length <= max) return clean.join(', ');
  return `${clean.slice(0, max).join(', ')} +${clean.length - max} more`;
}

/** Card menu line: chosen menu on any future stage; "host to choose"
 * only once a host exists and delivery/confirmed makes it relevant,
 * never needs-family noise. Past/cancelled/completed: no line. */
export function cardMenuLine(input: {
  menuNames?: string[]; isPast: boolean; stage: string;
  hasCook: boolean; hasDelivery: boolean;
}): string | null {
  if (input.isPast || ['cancelled', 'completed'].includes(input.stage)) {
    return null;
  }
  if (input.menuNames?.length) return `Menu: ${capMenuNames(input.menuNames)}`;
  const driverNeeded = input.hasCook && !input.hasDelivery;
  if (input.hasCook && (input.stage === 'confirmed' || driverNeeded)) {
    return 'Menu: host to choose';
  }
  return null;
}

export interface DialogShelter {
  name: string; meals_needed?: number;
  address?: string | null; notes?: string | null;
  city?: string | null; area?: string | null;
}

/** Confirm-dialog detail lines: menu when chosen, then each shelter
 * with address (city/area fallback) and notes. Shelter address only,
 * never a host home address. */
export function confirmDialogDetailLines(
  menuNames: string[] | undefined, shelters: DialogShelter[],
): string[] {
  const lines: string[] = [];
  if (menuNames?.length) lines.push(`Menu: ${capMenuNames(menuNames, 6)}`);
  for (const sh of shelters) {
    const where = sh.address?.trim()
      || [sh.area, sh.city].filter(Boolean).join(', ');
    if (where) lines.push(`${sh.name} address: ${where}`);
    if (sh.notes?.trim()) lines.push(`${sh.name} notes: ${sh.notes.trim()}`);
  }
  return lines;
}

export function partyMenuLine(
  menu: { name?: string }[] | undefined,
): string {
  const names = (menu ?? []).map((m) => m.name ?? '').filter(Boolean);
  return names.length ? `Menu: ${capMenuNames(names)}` : 'Menu not chosen yet';
}
