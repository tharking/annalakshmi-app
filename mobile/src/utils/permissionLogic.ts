/** Pure permission decisions, kept import-free so they can be unit
 * tested with plain Node (scripts/test-permissions.mjs).
 *
 * Camera/photos are just-in-time: a system prompt is only shown
 * after the person taps the action that needs it (Take photo,
 * Pick pictures). Push is ON by default (Kamal, Dec 28 2026):
 * the preference defaults true. After onboarding, an education
 * screen explains why before the OS prompt; only its Allow
 * button shows that prompt, once per user/device. It is skipped
 * if the person opted out in the app or already answered on
 * this device. Not now and an OS denial are respected (never
 * re-prompted on launch, never rewritten as an in-app opt-out);
 * the Push toggle can ask again. When the OS will not ask
 * again, the only honest next step is Settings, with the
 * in-app alternative still offered. */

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

export type PushDefaultAction =
  | 'register'     // permission granted: save/refresh the token
  | 'educate'      // show education; Allow then shows OS prompt
  | 'opted_out'    // in-app preference off: never prompt/register
  | 'already_asked' // prompted before on this device: do not nag
  | 'settings'     // OS denial is final: Settings is the only fix
  | 'unsupported'; // web/simulator: no push here

/** Push ON by default, without nagging or overriding a no.
 * `pushEnabled` is the saved preference (backend default true;
 * only an explicit toggle-off makes it false). */
export function pushDefaultAction(input: {
  pushEnabled: boolean;
  step: PermissionStep;
  alreadyPrompted: boolean;
}): PushDefaultAction {
  if (!input.pushEnabled) return 'opted_out';
  if (input.step === 'granted') return 'register';
  if (input.step === 'unsupported') return 'unsupported';
  if (input.step === 'settings') return 'settings';
  return input.alreadyPrompted ? 'already_asked' : 'educate';
}

/** Post-onboarding push education, shown before the OS prompt.
 * Kamal, Dec 28 2026: explain Signup changes and invites to
 * help serving meals first; Allow is the only path to the
 * system prompt, Not now leaves WhatsApp/inbox working. */
export const PUSH_EDUCATION = {
  title: 'Stay in the loop',
  body: 'Allow notifications and we will let you know about '
    + 'changes to your Signup and invites to help with '
    + 'serving meals.',
  points: [
    'Changes to your Signup',
    'Invites to help cook or deliver meals',
    'Reminders before you serve',
  ],
  footer: 'You can change this anytime in Notifications. '
    + 'WhatsApp and your in-app inbox still work if you '
    + 'choose Not now.',
  allow: 'Allow',
  notNow: 'Not now',
} as const;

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
