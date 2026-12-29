import type {
  FamilySection, ShelterSection,
} from '../navigation/types';

export const FAMILY_SECTIONS: FamilySection[] = [
  'overview', 'members', 'details', 'shelters', 'auto',
  'history', 'invites', 'notifications',
];
export const SHELTER_SECTIONS: ShelterSection[] = [
  'overview', 'address', 'signups', 'history', 'rotation',
  'menus', 'edit', 'closure',
];

export function asFamilySection(
  value?: string | null,
): FamilySection | undefined {
  return FAMILY_SECTIONS.includes(value as FamilySection)
    ? value as FamilySection : undefined;
}
export function asShelterSection(
  value?: string | null,
): ShelterSection | undefined {
  // Old ShelterManage section names land on the same jobs.
  const aliases: Record<string, ShelterSection> = {
    Signups: 'signups', volunteers: 'rotation',
    asks: 'signups', past: 'history', volunteers_in_rotation: 'rotation',
  };
  if (value && aliases[value]) return aliases[value];
  return SHELTER_SECTIONS.includes(value as ShelterSection)
    ? value as ShelterSection : undefined;
}

/** Family details deep link:
 *   annalakshmi://family/<familyId>?section=history
 *   https://<web>/family/<familyId>?section=members
 * Distinct from invite/family/<token> (family-group invites). */
export function parseFamilyDetailLink(url?: string | null): {
  familyId: string; section?: FamilySection;
} | null {
  if (!url) return null;
  if (/invite\/family\//.test(url)) return null;
  const match = /(?:^|\/)family\/([^/?#]+)(?:\/([^/?#]+))?/.exec(url);
  if (!match) return null;
  const query = /[?&]section=([^&#]+)/.exec(url)?.[1];
  return {
    familyId: decodeURIComponent(match[1]),
    section: asFamilySection(
      query ? decodeURIComponent(query) : match[2]),
  };
}

/** Shelter details deep link:
 *   annalakshmi://shelter/<shelterId>?section=signups
 *   https://<web>/shelter/<shelterId>?section=menus */
export function parseShelterDetailLink(url?: string | null): {
  shelterId: string; section?: ShelterSection;
} | null {
  if (!url) return null;
  const match = /(?:^|\/)shelter\/([^/?#]+)(?:\/([^/?#]+))?/.exec(url);
  if (!match) return null;
  const query = /[?&]section=([^&#]+)/.exec(url)?.[1];
  return {
    shelterId: decodeURIComponent(match[1]),
    section: asShelterSection(
      query ? decodeURIComponent(query) : match[2]),
  };
}

function webPath(): string | null {
  const loc = (globalThis as {
    location?: { pathname?: string; search?: string };
  }).location;
  if (!loc?.pathname) return null;
  return loc.pathname + (loc.search ?? '');
}
export function familyDetailFromWebUrl() {
  const path = webPath();
  return path ? parseFamilyDetailLink(path) : null;
}
export function shelterDetailFromWebUrl() {
  const path = webPath();
  return path ? parseShelterDetailLink(path) : null;
}
