/** Telemetry Phase A ($0) pure logic: allowlists and payload
 * shaping, script-testable without a renderer or network.
 * Privacy contract: no phone, name, email, payment handles, home
 * address/ZIP, message bodies, photos, minor data, OTPs, or
 * tokens ever leave the device in a telemetry payload. The server
 * re-checks every field (apps/core/telemetry.py); this is the
 * first of the two gates. */

export const ALLOWED_TELEMETRY_EVENTS = [
  'app_open', 'screen_view', 'signup_started', 'signup_completed',
  'invite_accepted', 'invite_declined', 'invite_skipped',
  'alternate_date_picked', 'menu_set', 'supply_claimed',
  'photo_uploaded', 'otp_requested', 'otp_verified',
  'ota_applied', 'api_error', 'push_registration',
] as const;
export type TelemetryEventName =
  (typeof ALLOWED_TELEMETRY_EVENTS)[number];

export const ALLOWED_PROPERTY_KEYS = [
  'screen', 'endpoint', 'status', 'source', 'role',
] as const;
export type TelemetryProperties = Partial<
  Record<(typeof ALLOWED_PROPERTY_KEYS)[number], string>>;

const PHONE_SHAPED = /\+?\d[\d\s().-]{6,}\d/;

/** Structured identifier (screen/endpoint/role): null when the
 * value looks like a phone number or email, so it is dropped
 * rather than sent. */
export function cleanIdentifier(
  value: unknown, maxLength = 120,
): string | null {
  const text = String(value ?? '').trim();
  if (PHONE_SHAPED.test(text) || text.includes('@')) return null;
  return text.slice(0, maxLength);
}

/** Keep only allowlisted property keys with safe values. Returns
 * null when an allowlisted value is phone/email-shaped, so the
 * whole event is dropped instead of partially sent. */
export function sanitizeProperties(
  raw?: Record<string, unknown> | null,
): TelemetryProperties | null {
  const props: TelemetryProperties = {};
  if (!raw) return props;
  for (const key of ALLOWED_PROPERTY_KEYS) {
    if (!(key in raw) || raw[key] === undefined || raw[key] === null) {
      continue;
    }
    const cleaned = cleanIdentifier(raw[key]);
    if (cleaned === null) return null;
    if (cleaned) props[key] = cleaned;
  }
  return props;
}

export interface TelemetryClientMeta {
  app_version: string;
  build_number: string;
  ota_update_id: string;
  platform: string;
}

export interface TelemetryEventPayload {
  event: TelemetryEventName;
  screen: string;
  properties: TelemetryProperties;
  occurred_at: string;
}

/** Build one event payload, or null when the event is not
 * allowlisted or any field is unsafe. */
export function buildEventPayload(
  event: string,
  screen: string,
  properties?: Record<string, unknown> | null,
  occurredAt: Date = new Date(),
): TelemetryEventPayload | null {
  if (!(ALLOWED_TELEMETRY_EVENTS as readonly string[]).includes(event)) {
    return null;
  }
  const cleanScreen = cleanIdentifier(screen);
  if (cleanScreen === null) return null;
  const props = sanitizeProperties(properties);
  if (props === null) return null;
  return {
    event: event as TelemetryEventName,
    screen: cleanScreen,
    properties: props,
    occurred_at: occurredAt.toISOString(),
  };
}

export interface ClientErrorPayload {
  error_type: string;
  message: string;
  stack: string;
  screen: string;
  os_version: string;
}

/** Build a crash report payload. Message/stack are truncated
 * here and scrubbed again server-side before storage. */
export function buildClientErrorPayload(
  error: { name?: string; message?: string; stack?: string },
  screen: string,
  osVersion: string,
): ClientErrorPayload | null {
  const errorType = cleanIdentifier(error.name || 'Error');
  const cleanScreen = cleanIdentifier(screen);
  if (!errorType || cleanScreen === null) return null;
  return {
    error_type: errorType,
    message: String(error.message ?? '').slice(0, 2000),
    stack: String(error.stack ?? '').slice(0, 8000),
    screen: cleanScreen,
    os_version: String(osVersion ?? '').slice(0, 40),
  };
}

/** Route pattern for api_error events: concrete ids (uuids,
 * numbers, long tokens) collapse to :id so no record id or
 * invite token is ever sent as an "endpoint". */
export function endpointPattern(path: string): string {
  return path
    .replace(/^\//, '')
    .split('?')[0]
    .split('/')
    .map((segment) => (
      /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(segment)
      || /^\d+$/.test(segment)
      || segment.length > 32
        ? ':id' : segment))
    .join('/')
    .slice(0, 120);
}

/** Diagnostics opt-out gate: when off, nothing is queued or sent. */
export function shouldSendTelemetry(optedOut: boolean): boolean {
  return !optedOut;
}
