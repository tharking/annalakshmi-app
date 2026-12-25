import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { api } from '../api/client';

/** Push registration, ready for the native builds.
 *
 * No-ops safely until all of these exist: a physical device, an
 * EAS project id in the build (extra.eas.projectId), and the
 * user's permission. Web never registers. Push is separate from
 * WhatsApp opt-in; the in-app inbox works regardless.
 */
export async function registerForPushNotifications(): Promise<
  'registered' | 'unsupported' | 'no_project' | 'denied' | 'error'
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
    let status = existing.status;
    if (status !== 'granted') {
      status = (await Notifications.requestPermissionsAsync()).status;
    }
    if (status !== 'granted') return 'denied';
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
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowAlert: true,
      shouldPlaySound: false,
      shouldSetBadge: true,
      shouldShowBanner: true,
      shouldShowList: true,
    }),
  });
}
