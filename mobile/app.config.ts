import type { ExpoConfig } from 'expo/config';

// App identity is configuration, not code: store account, bundle ID,
// package, scheme, and API domain can all be chosen/changed later via
// environment variables (local .env, EAS env, CI) without editing code.
// Defaults preserve the current identity so nothing breaks unset.
// See docs/configuration.md.
const env = (name: string, fallback: string): string =>
  process.env[name]?.trim() || fallback;

const config: ExpoConfig = {
  name: env('EXPO_PUBLIC_APP_NAME', 'Annalakshmi'),
  slug: env('EXPO_SLUG', 'annalakshmi'),
  scheme: env('EXPO_SCHEME', 'annalakshmi'),
  version: env('EXPO_PUBLIC_APP_VERSION', '0.1.0'),
  orientation: 'portrait',
  icon: './assets/icon.png',
  userInterfaceStyle: 'light',
  splash: {
    image: './assets/splash-icon.png',
    resizeMode: 'contain',
    backgroundColor: '#FFF8E7',
  },
  ios: {
    supportsTablet: true,
    bundleIdentifier: env('IOS_BUNDLE_IDENTIFIER', 'org.sewaseattle.annalakshmi'),
  },
  android: {
    package: env('ANDROID_PACKAGE', 'org.sewaseattle.annalakshmi'),
    adaptiveIcon: {
      foregroundImage: './assets/adaptive-icon.png',
      backgroundColor: '#FFF8E7',
    },
    // Permissions we never use stay out of the build, even if a
    // library would add them: no microphone, no location (shelter
    // and host addresses are typed/shared, never tracked), no
    // contacts (family numbers are typed by the family).
    blockedPermissions: [
      'android.permission.RECORD_AUDIO',
      'android.permission.ACCESS_FINE_LOCATION',
      'android.permission.ACCESS_COARSE_LOCATION',
      'android.permission.READ_CONTACTS',
    ],
  },
  notification: {
    icon: './assets/notification-icon.png',
    color: '#4B1E6E',
  },
  // OTA (Expo Updates): most releases ship over the air to the
  // build's channel (alpha/beta/production in eas.json) with no
  // store update. runtimeVersion follows the app version, so an
  // OTA update only reaches native builds with the same runtime;
  // native changes (new native module, permission, SDK upgrade,
  // icon/splash, bundle id) bump version and need a store build.
  // See docs/release-tracks.md.
  runtimeVersion: { policy: 'appVersion' },
  updates: {
    enabled: Boolean(process.env.EAS_PROJECT_ID?.trim()),
    url: process.env.EAS_PROJECT_ID?.trim()
      ? `https://u.expo.dev/${process.env.EAS_PROJECT_ID.trim()}`
      : undefined,
    checkAutomatically: 'ON_LOAD',
    fallbackToCacheTimeout: 0,
  },
  web: {
    favicon: './assets/favicon.png',
  },
  plugins: [
    'expo-secure-store',
    ['expo-image-picker', {
      // iOS purpose strings, shown only when the person taps
      // Take photo / Pick pictures on the upload screen.
      cameraPermission: 'Allow Annalakshmi to use your camera so you can take cook-together pictures for the thank-you post.',
      photosPermission: 'Allow Annalakshmi to access your photos so you can pick cook-together pictures for the thank-you post.',
      // Photos only, never video: no microphone anywhere.
      microphonePermission: false,
    }],
    ['expo-notifications', {
      icon: './assets/notification-icon.png',
      color: '#4B1E6E',
      mode: 'production',
    }],
  ],
  extra: {
    tagline: 'Together We Serve Better',
    releaseTrack: env('EXPO_PUBLIC_RELEASE_TRACK', 'alpha'),
    appVersion: env('EXPO_PUBLIC_APP_VERSION', '0.1.0'),
    apiBaseUrl: env('EXPO_PUBLIC_API_BASE_URL', 'http://localhost:8000/api/v1'),
    eas: {
      // Set EAS_PROJECT_ID after `eas init` under whichever Expo
      // account/organisation owns the project.
      projectId: process.env.EAS_PROJECT_ID?.trim() || undefined,
    },
  },
};

// Expo account/organisation that owns the EAS project (optional until
// the account is chosen; EAS CLI prompts/links on first build).
const owner = process.env.EXPO_OWNER?.trim();
if (owner) {
  config.owner = owner;
}

export default config;
