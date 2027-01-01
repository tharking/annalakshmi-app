/** Nearby-shelter mapping (Kamal, Dec 28 2026): there is no main
 * or primary family shelter. Selecting a nearby shelter maps
 * the family to that shelter and every other active shelter within
 * a direct 10-mile radius of it (no transitive chaining). The
 * backend does the mapping; mobile only computes neighbor names
 * for the picker note from shelter coordinates when available. */

export const NEARBY_RADIUS_MILES = 10;

export interface NearbyShelterLike {
  id: string | number;
  name: string;
  latitude?: number | null;
  longitude?: number | null;
  is_active?: boolean;
}

export function hasCoordinates(
  shelter?: NearbyShelterLike | null,
): boolean {
  return shelter != null
    && typeof shelter.latitude === 'number'
    && Number.isFinite(shelter.latitude)
    && typeof shelter.longitude === 'number'
    && Number.isFinite(shelter.longitude);
}

/** Latitude/longitude typed on a shelter form. Both blank clears
 * them; one alone cannot place the shelter, so it is refused. */
export function parseCoordinates(latitudeText: string, longitudeText: string):
  { latitude: number | null; longitude: number | null; error?: undefined }
  | { error: string } {
  const [lat, lng] = [latitudeText.trim(), longitudeText.trim()];
  if (!lat && !lng) return { latitude: null, longitude: null };
  if (!lat || !lng) {
    return { error: 'Add both latitude and longitude, or leave both blank.' };
  }
  const [latitude, longitude] = [Number(lat), Number(lng)];
  if (!(Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180)) {
    return {
      error: 'Latitude/longitude look wrong. Leave blank if unsure.' };
  }
  return { latitude, longitude };
}

/** Great-circle distance in miles, or undefined without coords. */
export function distanceMiles(
  a?: NearbyShelterLike | null,
  b?: NearbyShelterLike | null,
): number | undefined {
  if (!hasCoordinates(a) || !hasCoordinates(b)) return undefined;
  const rad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = rad(b!.latitude! - a!.latitude!);
  const dLng = rad(b!.longitude! - a!.longitude!);
  const h = Math.sin(dLat / 2) ** 2
    + Math.cos(rad(a!.latitude!)) * Math.cos(rad(b!.latitude!))
    * Math.sin(dLng / 2) ** 2;
  return 3958.8 * 2 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Other active shelters within a direct 10 miles of the picked
 * shelter, nearest first. Empty when coordinates are missing:
 * callers fall back to the generic note, never a guessed list. */
export function nearbyShelters<T extends NearbyShelterLike>(
  picked: T | undefined | null,
  shelters: T[],
): T[] {
  if (!picked || !hasCoordinates(picked)) return [];
  return shelters
    .filter((s) => String(s.id) !== String(picked.id)
      && s.is_active !== false)
    .map((s) => ({ shelter: s, miles: distanceMiles(picked, s) }))
    .filter((row): row is { shelter: T; miles: number } => (
      row.miles !== undefined && row.miles <= NEARBY_RADIUS_MILES))
    .sort((x, y) => x.miles - y.miles
      || x.shelter.name.localeCompare(y.shelter.name))
    .map((row) => row.shelter);
}

/** Picker note under "Select a nearby shelter". Names the direct
 * 10-mile neighbors when coordinates allow computing them; the
 * generic note otherwise. */
export function nearbyMappingNote(
  picked: NearbyShelterLike | undefined | null,
  shelters: NearbyShelterLike[],
  subject = 'Your family',
): string {
  const generic = `${subject} will also be mapped to other `
    + 'nearby shelters within 10 miles.';
  if (!picked || !hasCoordinates(picked)) return generic;
  const neighbors = nearbyShelters(picked, shelters);
  if (!neighbors.length) {
    return `No other shelters are within 10 miles of `
      + `${picked.name}.`;
  }
  return `${subject} will also be mapped to other nearby `
    + `shelters within 10 miles: `
    + `${neighbors.map((s) => s.name).join(', ')}.`;
}

/** Mapped shelter names from a response payload when the backend
 * sends them (mapped_shelter_names / mapped_shelters). */
export function mappedNamesFromResponse(
  source?: Record<string, unknown> | null,
): string[] {
  if (!source) return [];
  const names = source.mapped_shelter_names;
  if (Array.isArray(names)) {
    return names.filter(
      (n): n is string => typeof n === 'string' && Boolean(n));
  }
  const shelters = source.mapped_shelters;
  if (Array.isArray(shelters)) {
    return shelters.flatMap((s) => {
      if (typeof s === 'string') return [s];
      if (s && typeof s === 'object'
        && typeof (s as { name?: unknown }).name === 'string') {
        return [(s as { name: string }).name];
      }
      return [];
    });
  }
  return [];
}

const ADDED_COUNT_FIELDS = [
  'added_family_count', 'families_added_from_nearby',
  'nearby_families_added', 'mapped_family_count',
  'added_families_count', 'nearby_added_count',
] as const;

/** "Added N families from nearby shelters." when a shelter
 * create/edit response carries the auto-attach count. */
export function addedFamiliesText(
  source?: Record<string, unknown> | null,
): string | undefined {
  if (!source) return undefined;
  for (const field of ADDED_COUNT_FIELDS) {
    const value = source[field];
    if (typeof value === 'number' && Number.isFinite(value)) {
      return `Added ${value} `
        + `${value === 1 ? 'family' : 'families'} `
        + 'from nearby shelters.';
    }
    if (Array.isArray(value)) {
      return `Added ${value.length} `
        + `${value.length === 1 ? 'family' : 'families'} `
        + 'from nearby shelters.';
    }
  }
  return undefined;
}

/** Organizer flag for a shelter that cannot auto-map families
 * because it has no coordinates. */
export function missingCoordinatesText(
  shelter?: NearbyShelterLike | null,
): string | undefined {
  if (!shelter || hasCoordinates(shelter)) return undefined;
  return 'Add coordinates to auto-map nearby families.';
}
