import { Platform } from 'react-native';
import Constants from 'expo-constants';
import * as Updates from 'expo-updates';
import { API_BASE_URL, tokenStore } from '../api/base';
import { storage } from './storage';
import {
  buildClientErrorPayload, buildEventPayload, endpointPattern,
  shouldSendTelemetry,
  type TelemetryClientMeta, type TelemetryEventName,
  type TelemetryEventPayload, type TelemetryProperties,
} from './telemetryLogic';

/** Telemetry Phase A ($0): JS crash reports + allowlisted usage
 * events to our own backend. No vendor SDK. Fire-and-forget:
 * telemetry must never block, slow, or break the app, and it
 * respects the diagnostics opt-out (Profile > My privacy
 * choices) locally as well as server-side. Ingest requires
 * sign-in, so events queue in memory until a token exists
 * (app_open / otp events flush right after sign-in). */

const OPT_OUT_KEY = 'annalakshmi.diagnosticsOff';
const MAX_QUEUE = 100;
const FLUSH_AT = 20;
const FLUSH_DELAY_MS = 5000;

let optedOut: boolean | null = null;
let queue: TelemetryEventPayload[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;
let flushing = false;
let currentScreen = '';
let appOpenTracked = false;

function clientMeta(): TelemetryClientMeta {
  let otaUpdateId = '';
  try { otaUpdateId = Updates.updateId ?? ''; } catch { /* web/dev */ }
  return {
    app_version: Constants.expoConfig?.version ?? '',
    build_number: String(
      Constants.expoConfig?.ios?.buildNumber
      ?? Constants.expoConfig?.android?.versionCode ?? ''),
    ota_update_id: otaUpdateId,
    platform: Platform.OS,
  };
}

async function loadOptOut(): Promise<boolean> {
  if (optedOut !== null) return optedOut;
  try {
    optedOut = (await storage.getItemAsync(OPT_OUT_KEY)) === 'true';
  } catch {
    optedOut = false;
  }
  return optedOut;
}

/** Called when the privacy toggle loads/saves, so the device
 * stops sending immediately without waiting for the server. */
export function setDiagnosticsOptedOut(off: boolean): void {
  optedOut = off;
  if (off) {
    queue = [];
    if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; }
  }
  void storage.setItemAsync(OPT_OUT_KEY, off ? 'true' : 'false')
    .catch(() => {});
}

export function setCurrentScreen(screen: string): void {
  currentScreen = screen;
}

async function post(path: string, body: unknown): Promise<boolean> {
  try {
    const token = await tokenStore.get();
    if (!token) return false;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch(`${API_BASE_URL}/${path}`, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: `Token ${token}`,
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      return response.ok;
    } finally {
      clearTimeout(timer);
    }
  } catch {
    return false;
  }
}

export async function flushTelemetry(): Promise<void> {
  if (flushing || queue.length === 0) return;
  if (!shouldSendTelemetry(await loadOptOut())) { queue = []; return; }
  flushing = true;
  const batch = queue.slice(0, MAX_QUEUE);
  try {
    const ok = await post('telemetry/events/', {
      ...clientMeta(), events: batch,
    });
    // Drop the batch either way once a token existed: retrying a
    // rejected batch forever helps nobody. With no token yet
    // (pre-sign-in), keep the queue for the post-sign-in flush.
    const token = await tokenStore.get().catch(() => null);
    if (ok || token) queue = queue.slice(batch.length);
  } finally {
    flushing = false;
  }
}

function scheduleFlush(): void {
  if (queue.length >= FLUSH_AT) {
    void flushTelemetry();
    return;
  }
  if (flushTimer) return;
  flushTimer = setTimeout(() => {
    flushTimer = null;
    void flushTelemetry();
  }, FLUSH_DELAY_MS);
}

/** Queue one allowlisted event. Unknown events and unsafe
 * property values are dropped by the logic gate. */
export function trackEvent(
  event: TelemetryEventName,
  properties?: TelemetryProperties,
): void {
  void (async () => {
    if (!shouldSendTelemetry(await loadOptOut())) return;
    const payload = buildEventPayload(
      event, properties?.screen ?? currentScreen, properties);
    if (!payload) return;
    queue = [...queue.slice(-(MAX_QUEUE - 1)), payload];
    scheduleFlush();
  })().catch(() => {});
}

export function trackAppOpen(): void {
  if (appOpenTracked) return;
  appOpenTracked = true;
  trackEvent('app_open');
  // An OTA bundle running means the update applied on this launch.
  try {
    if (Updates.isEmbeddedLaunch === false && Updates.updateId) {
      trackEvent('ota_applied');
    }
  } catch { /* web/dev: no OTA */ }
}

export function trackScreenView(screen: string): void {
  if (!screen || screen === currentScreen) return;
  setCurrentScreen(screen);
  trackEvent('screen_view', { screen });
}

export function trackApiError(path: string, status: number): void {
  // Never report telemetry's own failures (would loop), and only
  // server-side failures count as health signal.
  if (path.startsWith('telemetry/') || status < 500) return;
  trackEvent('api_error', {
    endpoint: endpointPattern(path), status: String(status),
  });
}

/** CrashBoundary report. Sent immediately (not batched): the app
 * may be about to die. No-op when opted out or signed out. */
export function reportClientError(error: Error): void {
  void (async () => {
    if (!shouldSendTelemetry(await loadOptOut())) return;
    const payload = buildClientErrorPayload(
      error, currentScreen, String(Platform.Version ?? ''));
    if (!payload) return;
    await post('telemetry/errors/', { ...clientMeta(), ...payload });
  })().catch(() => {});
}
