/**
 * #77 dynamic waiting-stage wording. The waiting_for_pics stage
 * covers consented pics AND host details (who attended, meal,
 * meals, family name), so the label names what is actually
 * missing. Counts must be the consented count: an unconsented
 * upload does not satisfy the stage.
 */
export function waitingStageLabel(
  consentedPhotoCount?: number | null,
): string {
  return (consentedPhotoCount ?? 0) > 0
    ? 'Details needed' : 'Pics needed';
}

/** Generic stage name when no count is at hand (filters, tabs). */
export const WAITING_STAGE_GENERIC = 'Needs pics / details';

export function picsSharedLine(
  consentedPhotoCount?: number | null,
): string | null {
  const n = consentedPhotoCount ?? 0;
  if (!n) return null;
  return `✓ ${n} pic${n === 1 ? '' : 's'} shared`;
}
