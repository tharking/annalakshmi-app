import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';
import { API_BASE_URL } from '../api/client';
import type { AppConfig } from './releaseLogic';

export const APP_VERSION: string =
  Constants.expoConfig?.version ?? '0.1.0';
export const RELEASE_TRACK: string =
  (Constants.expoConfig?.extra?.releaseTrack as string) ?? 'alpha';
export const UPDATE_CHANNEL: string | null = Updates.channel ?? null;
export const RUNTIME_VERSION: string | null =
  Updates.runtimeVersion ?? null;

/** Backend compatibility + feature flags. Never blocks launch:
 * a failed fetch means "carry on with what shipped". */
export async function fetchAppConfig(): Promise<AppConfig | null> {
  try {
    const resp = await fetch(`${API_BASE_URL}/app-config/`, {
      headers: {
        'X-App-Version': APP_VERSION,
        'X-Release-Track': RELEASE_TRACK,
      },
    });
    if (!resp.ok) return null;
    return (await resp.json()) as AppConfig;
  } catch {
    return null;
  }
}

export type OtaResult =
  | { kind: 'unsupported'; message: string }
  | { kind: 'up_to_date'; message: string }
  | { kind: 'downloaded'; message: string }
  | { kind: 'error'; message: string };

/** Manual OTA check (Profile). Automatic check also runs on
 * load (app.config updates.checkAutomatically). Downloaded
 * updates apply on next launch unless the person restarts now;
 * we never force a restart mid-task. */
export async function checkForOtaUpdate(): Promise<OtaResult> {
  if (Platform.OS === 'web') {
    return {
      kind: 'unsupported',
      message: 'On the web you always have the latest version. '
        + 'Just refresh the page.',
    };
  }
  if (__DEV__ || !Updates.isEnabled) {
    return {
      kind: 'unsupported',
      message: 'Over-the-air updates turn on in the installed '
        + 'alpha, beta, and production builds.',
    };
  }
  try {
    const check = await Updates.checkForUpdateAsync();
    if (!check.isAvailable) {
      return { kind: 'up_to_date', message: 'You are up to date.' };
    }
    await Updates.fetchUpdateAsync();
    return {
      kind: 'downloaded',
      message: 'Update downloaded. It applies next time you open '
        + 'the app, or restart now from here.',
    };
  } catch {
    return {
      kind: 'error',
      message: 'Could not check for updates right now. '
        + 'Your current version keeps working.',
    };
  }
}

export async function restartForUpdate(): Promise<void> {
  if (Platform.OS !== 'web' && Updates.isEnabled) {
    await Updates.reloadAsync();
  }
}
