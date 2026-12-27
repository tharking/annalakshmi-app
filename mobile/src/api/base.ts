import Constants from 'expo-constants';
import { storage } from '../utils/storage';

// Alpha and beta run on the staging backend (Kamal, Dec 25, 2026);
// production switches environment later via build/OTA config.
// EXPO_PUBLIC_* values are inlined when a bundle is built, so an OTA
// published without the env var used to fall back to localhost and
// break sign-in on every phone (Dec 25). A non-dev build must never
// talk to localhost: fall back to the config extra, then staging.
// Kept in its own module so telemetry can reach the API base and
// token without an import cycle through the full client.
const STAGING_API_BASE_URL =
  'https://backend-staging-62aabd55.up.railway.app/api/v1';
const isLocalUrl = (url?: string | null): boolean =>
  !url || /localhost|127\.0\.0\.1/.test(url);
const configuredApiBaseUrl =
  process.env.EXPO_PUBLIC_API_BASE_URL
  ?? (Constants.expoConfig?.extra?.apiBaseUrl as string | undefined);
export const API_BASE_URL = __DEV__
  ? (configuredApiBaseUrl ?? 'http://localhost:8000/api/v1')
  : (isLocalUrl(configuredApiBaseUrl)
    ? STAGING_API_BASE_URL
    : configuredApiBaseUrl as string);

/** Build environment. Staging web builds show demo accounts and the
 * staging demo code; production builds never do. Set at build time
 * (EXPO_PUBLIC_APP_ENVIRONMENT=staging) by the Railway web service. */
export const APP_ENVIRONMENT =
  process.env.EXPO_PUBLIC_APP_ENVIRONMENT ?? 'production';
export const IS_STAGING = APP_ENVIRONMENT === 'staging';
/** WhatsApp simulation links exist only on staging/local backends;
 * production builds never show the entry (backend refuses too). */
export const IS_SIMULATION_ENV = IS_STAGING
  || APP_ENVIRONMENT === 'local' || __DEV__;

const TOKEN_KEY = 'annalakshmi.authToken';
export const tokenStore = {
  get: () => storage.getItemAsync(TOKEN_KEY),
  set: (token: string) => storage.setItemAsync(TOKEN_KEY, token),
  clear: () => storage.deleteItemAsync(TOKEN_KEY),
};
