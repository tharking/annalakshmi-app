import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';
import { API_BASE_URL } from '../api/client';
import { storage } from './storage';
import {
  LAST_UPDATE_CHECK_KEY, shouldReloadForOta,
} from './forceUpdateLogic';
import type { AppConfig } from './releaseLogic';

export const APP_VERSION: string =
  Constants.expoConfig?.version ?? '0.1.0';
/** Native build of the installed binary: Android versionCode /
 * iOS buildNumber from Constants.platform. This is the binary
 * itself, never the OTA-updated expoConfig (EAS remote
 * auto-increment does not write build numbers back into config),
 * so the force-update gate compares the right number. Null on
 * web / dev / Expo Go, where the gate fails open. */
export const NATIVE_BUILD: number | null = (() => {
  const raw = Platform.OS === 'android'
    ? Constants.platform?.android?.versionCode
    : Platform.OS === 'ios'
      ? Constants.platform?.ios?.buildNumber
      : null;
  const parsed = raw === null || raw === undefined ? NaN : Number(raw);
  return Number.isFinite(parsed) && parsed >= 0
    ? Math.floor(parsed) : null;
})();
export const RELEASE_TRACK: string =
  (Constants.expoConfig?.extra?.releaseTrack as string) ?? 'alpha';
export const UPDATE_CHANNEL: string | null = Updates.channel ?? null;
export const RUNTIME_VERSION: string | null =
  Updates.runtimeVersion ?? null;

/** Backend compatibility + feature flags + force-update config.
 * Bounded wait: the launch gate must not hang offline. A failed
 * or timed-out fetch returns null and the caller decides from
 * cache (cached block stays) or fails open (no cache). */
export async function fetchAppConfig(): Promise<AppConfig | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 6000);
  try {
    const resp = await fetch(`${API_BASE_URL}/app-config/`, {
      headers: {
        'X-App-Version': APP_VERSION,
        'X-Release-Track': RELEASE_TRACK,
        'X-Platform': Platform.OS,
        ...(NATIVE_BUILD !== null
          ? { 'X-Native-Build': String(NATIVE_BUILD) } : {}),
      },
      signal: controller.signal,
    });
    if (!resp.ok) return null;
    return (await resp.json()) as AppConfig;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

const OTA_RELOAD_KEY = 'annalakshmi.otaReloadedUpdateId';

/** Race a promise against a launch budget. On timeout the
 * underlying work may still finish in the background (a download
 * then applies on the next natural launch), but the caller has
 * moved on and must never reload after this returns null: that
 * would restart the app mid-task. */
async function withLaunchTimeout<T>(
  promise: Promise<T>, ms: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      promise,
      new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), ms);
      }),
    ]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/** Launch OTA, before sign-in/Home is usable: check, download,
 * and reload into the new bundle once per update id. Only call
 * this before the app is in use (launch, or "Check again" on the
 * hard-block screen) — never on resume or mid-task. The update
 * id is persisted before reloading so a reload that lands back
 * on the same update cannot loop. Returns true only when a
 * reload was actually requested. */
export async function checkDownloadAndReloadOtaOnce(): Promise<boolean> {
  if (Platform.OS === 'web' || __DEV__ || !Updates.isEnabled) {
    return false;
  }
  try {
    const check = await withLaunchTimeout(
      Updates.checkForUpdateAsync(), 8000);
    if (!check?.isAvailable) return false;
    const lastReloaded = await storage.getItemAsync(OTA_RELOAD_KEY);
    if (!shouldReloadForOta(check.manifest.id, lastReloaded)) {
      return false;
    }
    const fetched = await withLaunchTimeout(
      Updates.fetchUpdateAsync(), 20000);
    if (!fetched?.isNew) return false;
    const updateId = fetched.manifest.id;
    if (!shouldReloadForOta(updateId, lastReloaded)) return false;
    await storage.setItemAsync(OTA_RELOAD_KEY, updateId);
    await Updates.reloadAsync();
    return true;
  } catch {
    // Offline / update server error: current bundle keeps
    // working and the config gate still runs.
    return false;
  }
}

export type OtaResult =
  | { kind: 'unsupported'; message: string }
  | { kind: 'up_to_date'; message: string }
  | { kind: 'downloaded'; message: string }
  | { kind: 'error'; message: string };

/** Manual OTA check (Profile): always runs and resets the
 * monthly automatic-check clock. Downloaded
 * updates apply on next launch unless the person restarts now;
 * we never force a restart mid-task. */
export async function checkForOtaUpdate(): Promise<OtaResult> {
  void storage.setItemAsync(
    LAST_UPDATE_CHECK_KEY, new Date().toISOString());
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
