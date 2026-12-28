import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { api } from '../api/client';
import {
  nextPermissionStep, pushDefaultAction, type PermissionStep,
} from './permissionLogic';
import { storage } from './storage';
import { colors } from '../theme';
import { trackEvent } from './telemetry';

/** Push registration, ready for the native builds.
 *
 * No-ops safely until all of these exist: a physical device, an
 * EAS project id in the build (extra.eas.projectId), and the
 * user's permission. Web never registers. Push is separate from
 * WhatsApp opt-in; the in-app inbox works regardless.
 *
 * Every registration outcome is reported to telemetry as
 * push_registration with the result code in `status` (and
 * prompt/silent in `source`), so a broken token fetch is
 * distinguishable from a person declining permission. Result
 * codes are deliberately distinct: a registration error is
 * never reported or shown as permission-denied.
 */
export type PushRegistrationResult =
  | 'registered' // token fetched and saved on the backend
  | 'unsupported' // web or simulator: push cannot work here
  | 'no_project' // build has no EAS project id yet
  | 'not_granted' // silent path: permission not granted, not asked
  | 'denied' // asked just now, person said no (can ask again)
  | 'opted_out' // in-app push preference off; not asked/registered
  | 'already_asked' // education/prompt already answered here
  | 'education_declined' // chose Not now; OS was not asked
  | 'preference_error' // could not read preference; not asked
  | 'settings' // permission off at OS level; fix in phone settings
  | 'token_error' // Expo could not issue a push token
  | 'register_error' // backend did not save the token
  | 'error'; // anything else (permission read, channel setup)

export function isPushRegistrationError(
  result: PushRegistrationResult,
): boolean {
  return result === 'token_error'
    || result === 'register_error'
    || result === 'error';
}

/** Android notification channel, created at launch (not only
 * when the Push toggle is tapped) so a push arriving before
 * anyone opens Notifications still lands on the channel the
 * backend addresses (channelId "default", priority high).
 * Note: Android fixes a channel's importance at first creation;
 * installs that already created it at DEFAULT keep that until
 * the person changes it in phone settings. */
export async function ensureAndroidPushChannel(): Promise<void> {
  if (Platform.OS !== 'android') return;
  await Notifications.setNotificationChannelAsync('default', {
    name: 'Annalakshmi',
    importance: Notifications.AndroidImportance.HIGH,
    vibrationPattern: [0, 250, 250, 250],
    lightColor: colors.purple,
  });
}

/** Current device permission step, without prompting. The
 * Notifications screen uses this to show rationale / Open settings
 * instead of surprising the person with a system prompt. */
export async function pushPermissionStep(): Promise<PermissionStep> {
  if (Platform.OS === 'web' || !Device.isDevice) return 'unsupported';
  try {
    const existing = await Notifications.getPermissionsAsync();
    return nextPermissionStep(existing, Platform.OS, 'notifications');
  } catch {
    return 'unsupported';
  }
}

/** Register this device for push. `prompt` is true from the
 * explicit Push toggle tap, or from Allow on the post-onboarding
 * education screen (completePushEducation). */
export async function registerForPushNotifications(
  options?: { prompt?: boolean },
): Promise<PushRegistrationResult> {
  const source = options?.prompt ? 'prompt' : 'silent';
  const finish = (result: PushRegistrationResult) => {
    trackEvent('push_registration', { status: result, source });
    return result;
  };
  try {
    if (Platform.OS === 'web' || !Device.isDevice) {
      return finish('unsupported');
    }
    const projectId = Constants.expoConfig?.extra?.eas?.projectId
      ?? Constants.easConfig?.projectId;
    if (!projectId) return finish('no_project');
    await ensureAndroidPushChannel();
    const existing = await Notifications.getPermissionsAsync();
    const step = nextPermissionStep(existing, Platform.OS, 'notifications');
    if (step === 'settings') return finish('settings');
    if (step !== 'granted') {
      // Silent path never prompts, and "not asked" is not a
      // denial: report it as its own result.
      if (!options?.prompt) return finish('not_granted');
      const asked = await Notifications.requestPermissionsAsync();
      if (asked.status !== 'granted') {
        return finish(asked.canAskAgain ? 'denied' : 'settings');
      }
    }
    let token: Notifications.ExpoPushToken;
    try {
      token = await Notifications.getExpoPushTokenAsync({ projectId });
    } catch {
      return finish('token_error');
    }
    try {
      await api.registerPushDevice(token.data, Platform.OS);
    } catch {
      return finish('register_error');
    }
    return finish('registered');
  } catch {
    return finish('error');
  }
}

const pushDefaultPromptedKey = (userId: string | number) =>
  `annalakshmi.pushDefaultPrompted.${userId}`;

export type PushDefaultPreparation =
  | PushRegistrationResult
  | 'education'; // show education; do not prompt the OS yet

/** Push ON by default (Kamal, Dec 28 2026). Called once the
 * signed-in app is past onboarding. The saved preference
 * defaults true on the backend; only an explicit toggle-off
 * makes it false, and that opt-out is never prompted over.
 * Already-granted devices register silently. If permission is
 * still undetermined, return 'education' so the app can explain
 * Signup changes and serving-meal invites before any OS prompt.
 * Nothing is marked yet: if the app is killed on the education
 * screen, it can be shown again next launch. */
export async function preparePushOnByDefault(
  userId: string | number,
): Promise<PushDefaultPreparation> {
  const finish = (result: PushRegistrationResult) => {
    trackEvent('push_registration', { status: result, source: 'default' });
    return result;
  };
  let pushEnabled: boolean;
  try {
    pushEnabled = (await api.notificationPreferences()).push_enabled;
  } catch {
    // Preference unknown (offline?): never prompt over a possible
    // opt-out. The next launch retries.
    return finish('preference_error');
  }
  const step = await pushPermissionStep();
  const promptedKey = pushDefaultPromptedKey(userId);
  const alreadyPrompted = step === 'request'
    ? (await storage.getItemAsync(promptedKey)) === '1'
    : false;
  const action = pushDefaultAction(
    { pushEnabled, step, alreadyPrompted });
  if (action === 'opted_out') return finish('opted_out');
  if (action === 'unsupported') return finish('unsupported');
  if (action === 'settings') return finish('settings');
  if (action === 'already_asked') return finish('already_asked');
  if (action === 'register') {
    return registerForPushNotifications({ prompt: false });
  }
  return 'education';
}

/** Finish the education screen. Either choice is remembered
 * per user/device so launch never nags. Not now does not ask
 * the OS and does not rewrite the saved preference as an
 * opt-out; the Push toggle can still ask later. Allow marks
 * before prompting, so an app kill mid-prompt does not nag.
 * An OS denial likewise leaves the preference on: allowing
 * notifications later in phone settings turns push on. */
export async function completePushEducation(
  userId: string | number,
  allow: boolean,
): Promise<PushRegistrationResult> {
  await storage.setItemAsync(pushDefaultPromptedKey(userId), '1');
  if (!allow) {
    trackEvent('push_registration', {
      status: 'education_declined', source: 'education',
    });
    return 'education_declined';
  }
  return registerForPushNotifications({ prompt: true });
}

/** Foreground presentation + Android channel at launch. Called
 * once from App.tsx before first render; never blocks launch. */
export function configurePushPresentation() {
  if (Platform.OS === 'web') return;
  try {
    Notifications.setNotificationHandler({
      handleNotification: async () => ({
        shouldShowAlert: true,
        shouldPlaySound: false,
        shouldSetBadge: true,
        shouldShowBanner: true,
        shouldShowList: true,
      }),
    });
  } catch { /* push never blocks launch */ }
  void ensureAndroidPushChannel().catch(() => {
    /* channel setup never blocks launch; registration retries */
  });
}

export interface PushTapTarget {
  notificationId?: string;
  deepLink?: { route?: string; params?: Record<string, unknown> };
  /** Stable per-notification key so cold-start + listener do
   * not navigate twice for the same tap. */
  tapKey: string;
}

function targetFromResponse(
  response: Notifications.NotificationResponse,
): PushTapTarget {
  const data = (response.notification.request.content.data
    ?? {}) as Record<string, unknown>;
  const deepLink = data.deep_link as
    PushTapTarget['deepLink'] | undefined;
  return {
    notificationId: typeof data.notification_id === 'string'
      ? data.notification_id : undefined,
    deepLink: deepLink && typeof deepLink === 'object'
      ? deepLink : undefined,
    tapKey: response.notification.request.identifier,
  };
}

/** Push tap deep link: fires when the person taps a push while
 * the app is running or backgrounded. Returns an unsubscribe
 * function. Navigation itself lives in the navigation layer,
 * which owns the container ref and sign-in state. */
export function addPushTapListener(
  handler: (target: PushTapTarget) => void,
): () => void {
  if (Platform.OS === 'web') return () => {};
  try {
    const subscription = Notifications
      .addNotificationResponseReceivedListener((response) => {
        handler(targetFromResponse(response));
      });
    return () => subscription.remove();
  } catch {
    return () => {};
  }
}

/** The tap that cold-started the app, if any. Checked once at
 * launch; the caller dedupes against the live listener by
 * tapKey. */
export async function getInitialPushTap():
Promise<PushTapTarget | null> {
  if (Platform.OS === 'web') return null;
  try {
    const response = await Notifications
      .getLastNotificationResponseAsync();
    return response ? targetFromResponse(response) : null;
  } catch {
    return null;
  }
}
