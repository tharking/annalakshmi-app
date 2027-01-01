/** Pure force-update logic: config normalization + gate decision.
 * Tested by scripts/test-force-update.mjs. No React Native imports,
 * so the same rules run in the app and in node tests.
 *
 * Contract (GET /api/v1/app-config/, additive fields):
 *   force_update_enabled       boolean kill switch (false = no gate)
 *   min_android_version_code   e.g. 5
 *   min_ios_build_number       e.g. 9
 *   latest_android_version_code
 *   latest_ios_build_number
 *   force_update_after         e.g. "2027-01-04" (grace through
 *                              that local day; hard block after)
 *   android_update_url / ios_update_url   store/TestFlight link
 *                              (update_url accepted as a shared link)
 *
 * Missing fields fall back to the values above so an OTA carrying
 * this gate still protects old native builds before the backend
 * fields land. An explicit force_update_enabled=false always wins.
 */

export const FORCE_UPDATE_DEFAULTS = {
  min_android_version_code: 5,
  min_ios_build_number: 9,
  latest_android_version_code: 5,
  latest_ios_build_number: 9,
  force_update_after: '2027-01-04',
} as const;

export interface NormalizedForceUpdateConfig {
  enabled: boolean;
  minBuild: number;
  latestBuild: number;
  forceUpdateAfter: string;
  updateUrl: string | null;
}

export type ForceUpdateDecision =
  | { kind: 'ok' }
  | {
      kind: 'soft' | 'hard';
      build: number;
      minBuild: number;
      latestBuild: number;
      belowMin: boolean;
      forceUpdateAfter: string;
      updateUrl: string | null;
    };

function asRecord(raw: unknown): Record<string, unknown> | null {
  return raw && typeof raw === 'object' && !Array.isArray(raw)
    ? raw as Record<string, unknown>
    : null;
}

/** Build numbers arrive as numbers; accept numeric strings too.
 * 0 is a real value (never below minimum), not "missing". */
function parseBuild(value: unknown): number | null {
  const n = typeof value === 'number'
    ? value
    : typeof value === 'string' && value.trim()
      ? Number(value)
      : NaN;
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : null;
}

function parseEnabled(value: unknown): boolean {
  // Kill switch: only an explicit false turns the gate off.
  return !(value === false || value === 0 || value === 'false');
}

const STORE_URL = /^(https:\/\/|market:\/\/|itms-apps:\/\/)/i;

function pickUpdateUrl(
  config: Record<string, unknown>, platform: string): string | null {
  const keys = platform === 'android'
    ? ['android_update_url', 'android_store_url', 'play_store_url',
      'google_play_url', 'update_url', 'store_url']
    : ['ios_update_url', 'ios_store_url', 'app_store_url',
      'testflight_url', 'update_url', 'store_url'];
  for (const key of keys) {
    const value = config[key];
    if (typeof value === 'string' && STORE_URL.test(value.trim())) {
      return value.trim();
    }
  }
  return null;
}

export function normalizeForceUpdateConfig(
  raw: unknown, platform: string,
): NormalizedForceUpdateConfig | null {
  const config = asRecord(raw);
  if (!config) return null;
  const isAndroid = platform === 'android';
  const minBuild = parseBuild(isAndroid
    ? config.min_android_version_code
    : config.min_ios_build_number)
    ?? (isAndroid
      ? FORCE_UPDATE_DEFAULTS.min_android_version_code
      : FORCE_UPDATE_DEFAULTS.min_ios_build_number);
  const latestParsed = parseBuild(isAndroid
    ? config.latest_android_version_code
    : config.latest_ios_build_number);
  const latestBuild = Math.max(minBuild, latestParsed ?? Math.max(
    minBuild,
    isAndroid
      ? FORCE_UPDATE_DEFAULTS.latest_android_version_code
      : FORCE_UPDATE_DEFAULTS.latest_ios_build_number));
  const after = typeof config.force_update_after === 'string'
    && config.force_update_after.trim()
    ? config.force_update_after.trim()
    : FORCE_UPDATE_DEFAULTS.force_update_after;
  return {
    enabled: parseEnabled(config.force_update_enabled),
    minBuild,
    latestBuild,
    forceUpdateAfter: after,
    updateUrl: pickUpdateUrl(config, platform),
  };
}

/** Instant the hard block starts. A date-only value means grace
 * runs through that local day ("after 2027-01-04" blocks from
 * Jan 5 local). A full timestamp blocks after that instant.
 * Unparseable values fall back to the default date. */
export function hardBlockStartsAt(forceUpdateAfter: string): number {
  const value = String(forceUpdateAfter || '').trim();
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) {
    const [, y, m, d] = dateOnly;
    return new Date(Number(y), Number(m) - 1, Number(d) + 1).getTime();
  }
  const parsed = Date.parse(value);
  if (Number.isFinite(parsed)) return parsed + 1;
  return hardBlockStartsAt(FORCE_UPDATE_DEFAULTS.force_update_after);
}

export function forceUpdateDecision(input: {
  platform: string;
  /** Native build: Android versionCode / iOS buildNumber. */
  build: number | null;
  config: unknown;
  now?: Date;
}): ForceUpdateDecision {
  const { platform, build } = input;
  // Web always serves the latest bundle; unknown platforms and
  // unknown native builds (dev / Expo Go) fail open.
  if (platform !== 'android' && platform !== 'ios') return { kind: 'ok' };
  if (build === null || !Number.isFinite(build)) return { kind: 'ok' };
  const config = normalizeForceUpdateConfig(input.config, platform);
  if (!config || !config.enabled) return { kind: 'ok' };
  if (build >= config.latestBuild) return { kind: 'ok' };
  const belowMin = build < config.minBuild;
  const now = (input.now ?? new Date()).getTime();
  const hard = belowMin && now >= hardBlockStartsAt(config.forceUpdateAfter);
  return {
    kind: hard ? 'hard' : 'soft',
    build,
    minBuild: config.minBuild,
    latestBuild: config.latestBuild,
    belowMin,
    forceUpdateAfter: config.forceUpdateAfter,
    updateUrl: config.updateUrl,
  };
}

/** Offline rule: a fresh fetch wins; with no fetch, the cached
 * config is re-evaluated against today's date and this build
 * (a cached block stays blocked, grace expiring while offline
 * still hard-blocks); with neither, fail open. */
export function resolveForceUpdateDecision(input: {
  platform: string;
  build: number | null;
  fetchedConfig: unknown;
  cachedConfig: unknown;
  now?: Date;
}): ForceUpdateDecision {
  const config = asRecord(input.fetchedConfig)
    ?? asRecord(input.cachedConfig);
  if (!config) return { kind: 'ok' };
  return forceUpdateDecision({ ...input, config });
}

/** Cached config is stored as { fetched_at, config } JSON. */
export function parseCachedForceUpdateConfig(
  text: string | null,
): Record<string, unknown> | null {
  if (!text) return null;
  try {
    const parsed = asRecord(JSON.parse(text));
    return asRecord(parsed?.config) ?? parsed;
  } catch {
    return null;
  }
}

/** Local calendar day key, for the once-a-day soft prompt. */
export function localDateKey(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-`
    + pad(date.getDate());
}

export function shouldShowSoftPrompt(
  lastShownDateKey: string | null, now: Date): boolean {
  return lastShownDateKey !== localDateKey(now);
}

/** OTA launch reload happens once per update id: if the same
 * update is offered again after a reload (or the reload failed),
 * never loop. No id means no auto-reload; the downloaded update
 * then applies on the next natural launch. */
export function shouldReloadForOta(
  updateId: string | null | undefined,
  lastReloadedUpdateId: string | null | undefined,
): boolean {
  return Boolean(updateId) && updateId !== lastReloadedUpdateId;
}

/** Human date for copy, without timezone-shifting a date-only
 * value into the previous day. */
export function formatForceUpdateDate(forceUpdateAfter: string): string {
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/
    .exec(String(forceUpdateAfter || '').trim());
  const date = dateOnly
    ? new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1,
      Number(dateOnly[3]))
    : new Date(forceUpdateAfter);
  if (Number.isNaN(date.getTime())) return forceUpdateAfter;
  return date.toLocaleDateString(undefined, {
    month: 'long', day: 'numeric', year: 'numeric',
  });
}

/** Monthly update check (Kamal, Jan 1 2027): automatic OTA +
 * config checks at most once every 30 days, so launch/resume
 * open instantly with no spinner. Exceptions: Profile manual
 * check and hard-block "Check again" always run and reset the
 * clock; a build below the minimum whose hard-block deadline is
 * within 30 days re-checks daily so nobody drifts past it. */
export const LAST_UPDATE_CHECK_KEY =
  'annalakshmi.lastUpdateCheckAt';
export const UPDATE_CHECK_INTERVAL_MS = 30 * 24 * 60 * 60 * 1000;
const GRACE_RECHECK_INTERVAL_MS = 24 * 60 * 60 * 1000;

export function shouldCheckForUpdates(input: {
  lastCheckAt: string | null;
  platform: string;
  build: number | null;
  cachedConfig: unknown;
  now?: Date;
}): boolean {
  const last = input.lastCheckAt
    ? Date.parse(input.lastCheckAt) : NaN;
  if (!Number.isFinite(last)) return true;
  const now = (input.now ?? new Date()).getTime();
  if (now - last >= UPDATE_CHECK_INTERVAL_MS) return true;
  // Grace window: cached config says below minimum and the
  // hard-block deadline is near (or passed) — daily re-check.
  const decision = resolveForceUpdateDecision({
    platform: input.platform, build: input.build,
    fetchedConfig: null, cachedConfig: input.cachedConfig,
    now: new Date(now),
  });
  if (decision.kind !== 'ok' && decision.belowMin
    && hardBlockStartsAt(decision.forceUpdateAfter) - now
      <= UPDATE_CHECK_INTERVAL_MS) {
    return now - last >= GRACE_RECHECK_INTERVAL_MS;
  }
  return false;
}
