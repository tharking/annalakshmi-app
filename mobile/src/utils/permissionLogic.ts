/** Pure permission decisions, kept import-free so they can be unit
 * tested with plain Node (scripts/test-permissions.mjs).
 *
 * Just-in-time rule: a system prompt is only ever shown after the
 * person taps the action that needs it (Take photo, Pick pictures,
 * turning push on). Sign-in, signup and opening a screen never
 * prompt. When the OS will not ask again, the only honest next
 * step is Settings, with the in-app alternative still offered. */

export type PermissionKind = 'notifications' | 'camera' | 'photos';

export interface PermissionState {
  status: 'granted' | 'denied' | 'undetermined';
  canAskAgain: boolean;
  granted?: boolean;
}

export type PermissionStep =
  | 'granted'      // proceed with the action
  | 'request'      // OS will still show its prompt
  | 'settings'     // OS will not ask again; offer Settings
  | 'unsupported'; // this platform cannot do it (e.g. push on web)

export function nextPermissionStep(
  state: PermissionState | undefined,
  platform: string,
  kind: PermissionKind,
): PermissionStep {
  if (platform === 'web') {
    // The browser file picker needs no app permission, and web push
    // is not offered; the in-app inbox covers notifications.
    return kind === 'photos' ? 'granted' : 'unsupported';
  }
  if (!state) return 'request';
  if (state.granted || state.status === 'granted') return 'granted';
  if (state.status === 'undetermined') return 'request';
  return state.canAskAgain ? 'request' : 'settings';
}

/** Why we ask, shown on the screen before the system prompt. Plain
 * words, one sentence, what happens if they say no. */
export const PERMISSION_RATIONALE: Record<PermissionKind, string> = {
  notifications:
    'Push tells you about signup offers and reminders on this '
    + 'phone, with the same buttons as WhatsApp. Saying no changes '
    + 'nothing else: WhatsApp messages and the inbox above still work.',
  camera:
    'The camera is only used when you tap Take photo, for '
    + 'cook-together pictures for the thank-you post. You can '
    + 'always pick pictures you already took instead.',
  photos:
    'Picking pictures opens your photo picker so you choose '
    + 'exactly which cook-together pictures to upload. Nothing '
    + 'else in your library is read.',
};

/** Shown after a no, with an Open settings button beside it. */
export const PERMISSION_DENIED: Record<PermissionKind, string> = {
  notifications:
    'Push is off for this phone. WhatsApp messages and the inbox '
    + 'above still work. To turn push on, allow notifications for '
    + 'Annalakshmi in your phone settings.',
  camera:
    'Camera access is off. You can still pick pictures you '
    + 'already took, or allow the camera for Annalakshmi in your '
    + 'phone settings.',
  photos:
    'Photo access is off. You can allow photos for Annalakshmi '
    + 'in your phone settings, then pick pictures again.',
};
