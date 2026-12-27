import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { api } from '../api/client';
import {
  nextPermissionStep, type PermissionStep,
} from './permissionLogic';

/** Push registration, ready for the native builds.
 *
 * No-ops safely until all of these exist: a physical device, an
 * EAS project id in the build (extra.eas.projectId), and the
 * user's permission. Web never registers. Push is separate from
 * WhatsApp opt-in; the in-app inbox works regardless.
 */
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

/** Register this device for push. `prompt` is true only from the
 * explicit Push toggle tap (just-in-time, rationale on screen).
 * The sign-in path passes prompt:false so signing in never shows
 * a system permission prompt; it only re-registers a device that
 * already granted permission. */
export async function registerForPushNotifications(
  options?: { prompt?: boolean },
): Promise<
  'registered' | 'unsupported' | 'no_project' | 'denied'
  | 'settings' | 'error'
> {
  try {
    if (Platform.OS === 'web' || !Device.isDevice) return 'unsupported';
    const projectId = Constants.expoConfig?.extra?.eas?.projectId
      ?? Constants.easConfig?.projectId;
    if (!projectId) return 'no_project';
    if (Platform.OS === 'android') {
      await Notifications.setNotificationChannelAsync('default', {
        name: 'Annalakshmi',
        importance: Notifications.AndroidImportance.DEFAULT,
      });
    }
    const existing = await Notifications.getPermissionsAsync();
    const step = nextPermissionStep(existing, Platform.OS, 'notifications');
    if (step === 'settings') return 'settings';
    if (step !== 'granted') {
      if (!options?.prompt) return 'denied';
      const asked = await Notifications.requestPermissionsAsync();
      if (asked.status !== 'granted') {
        return asked.canAskAgain ? 'denied' : 'settings';
      }
    }
    const token = await Notifications.getExpoPushTokenAsync(
      { projectId });
    await api.registerPushDevice(token.data, Platform.OS);
    return 'registered';
  } catch {
    return 'error';
  }
}

/** Foreground push presentation + tap deep link are wired in
 * App.tsx via Notifications listeners; the payload carries
 * notification_id + deep_link from the backend. */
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
}
