/** Clean display for imported names: strip WhatsApp ~, hide phone-as-name,
 * shorten comma-separated multi-person family names. */
export function displayName(raw?: string | null, fallback = 'Name not added yet'): string {
  const name = (raw ?? '').trim().replace(/^~\s*/, '');
  if (!name) return fallback;
  if (/^\+?[\d\s().-]{7,}$/.test(name)) return fallback;
  const parts = name.split(',').map((p) => p.trim()).filter(Boolean);
  if (parts.length > 1) {
    const first = parts[0].replace(/^~\s*/, '');
    return `${first} family (+${parts.length - 1} more)`;
  }
  return name;
}
export function isUnnamed(raw?: string | null): boolean {
  return displayName(raw) === 'Name not added yet';
}
