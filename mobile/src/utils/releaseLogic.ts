/** Pure release logic: version compare + update decision.
 * Tested by scripts/test-release.mjs. */

export type ReleaseTrack = 'alpha' | 'beta' | 'production' | 'local';

export interface AppConfig {
  release_track: string;
  beta_invite_only: boolean;
  min_supported_app_version: string;
  latest_app_version: string;
  maintenance_message: string;
  feature_flags: Record<string, boolean>;
  // Force update (native builds only; see forceUpdateLogic.ts).
  // Optional so older backends without the fields still parse;
  // the gate applies its documented defaults for missing values
  // and an explicit force_update_enabled=false disables it.
  force_update_enabled?: boolean;
  min_android_version_code?: number;
  min_ios_build_number?: number;
  latest_android_version_code?: number;
  latest_ios_build_number?: number;
  force_update_after?: string;
  android_update_url?: string;
  ios_update_url?: string;
  update_url?: string;
}

/** -1 / 0 / 1 numeric semver-ish compare; missing parts are 0. */
export function compareVersions(a: string, b: string): number {
  const pa = String(a || '0').split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b || '0').split('.').map((n) => parseInt(n, 10) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i += 1) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0);
    if (d !== 0) return d < 0 ? -1 : 1;
  }
  return 0;
}

export type UpdateDecision =
  | { kind: 'ok' }
  | { kind: 'maintenance'; message: string }
  | { kind: 'store_update_required'; minVersion: string };

/** Backend compatibility gate. OTA handles same-runtime fixes;
 * below the minimum, only a store build can help, so say so
 * plainly instead of failing mysteriously. */
export function updateDecision(
  appVersion: string, config: AppConfig | null): UpdateDecision {
  if (!config) return { kind: 'ok' };
  if (config.maintenance_message) {
    return { kind: 'maintenance', message: config.maintenance_message };
  }
  if (compareVersions(appVersion, config.min_supported_app_version) < 0) {
    return {
      kind: 'store_update_required',
      minVersion: config.min_supported_app_version,
    };
  }
  return { kind: 'ok' };
}

export function flagEnabled(
  config: AppConfig | null, flag: string, fallback = true): boolean {
  if (!config) return fallback;
  return config.feature_flags?.[flag] ?? fallback;
}

export const TRACK_LABEL: Record<string, string> = {
  alpha: 'Alpha (internal testing)',
  beta: 'Beta (invited families)',
  production: 'Production',
  local: 'Local development',
};
