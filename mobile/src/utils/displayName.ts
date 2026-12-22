/** Clean display for imported names: strip WhatsApp ~, hide phone-as-name,
 * shorten comma-separated multi-person family names. Masked names
 * ("•••", "•••1234", "***") read as broken, so they get a readable
 * label instead of bullets. */
const MASKED_NAME = /^[•·.*\s-]*\d{0,4}$/;
export function isMaskedName(raw?: string | null): boolean {
  const name = (raw ?? '').trim();
  return Boolean(name) && /[•*]/.test(name) && MASKED_NAME.test(name);
}
export function displayName(raw?: string | null, fallback = 'Name not added yet'): string {
  const name = (raw ?? '').trim().replace(/^~\s*/, '');
  if (!name || isPlaceholderFamilyName(name)) return fallback;
  if (/^\+?[\d\s().-]{7,}$/.test(name)) return fallback;
  const parts = name.split(',').map((p) => p.trim()).filter(Boolean)
    .filter((p) => !isMaskedName(p));
  if (!parts.length) return fallback;
  if (parts.length > 1) {
    const first = parts[0].replace(/^~\s*/, '');
    return `${first} family (+${parts.length - 1} more)`;
  }
  return parts[0];
}
/** Placeholder names from auto-created one-person families / imports.
 * Onboarding must prompt for the real name instead of showing these. */
export function isPlaceholderFamilyName(raw?: string | null): boolean {
  return ['my family', 'family', 'unknown', 'me', '']
    .includes((raw ?? '').trim().toLowerCase()) || isMaskedName(raw);
}
export function isPlaceholderPersonName(raw?: string | null): boolean {
  return ['me', 'myself', 'primary member', 'unknown', '']
    .includes((raw ?? '').trim().toLowerCase()) || isMaskedName(raw);
}
export function isUnnamed(raw?: string | null): boolean {
  return displayName(raw) === 'Name not added yet';
}
