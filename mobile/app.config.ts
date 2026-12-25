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
    // No microphone use anywhere; keep the permission out.
    blockedPermissions: ['android.permission.RECORD_AUDIO'],
  },
  notification: {
    icon: './assets/notification-icon.png',
    color: '#4B1E6E',
  },
  runtimeVersion: { policy: 'appVersion' },
  web: {
    favicon: './assets/favicon.png',
  },
  plugins: [
    'expo-secure-store',
    ['expo-image-picker', {
      photosPermission: 'Allow Annalakshmi to access your photos so you can upload cooking party pictures.',
    }],
    ['expo-notifications', {
      icon: './assets/notification-icon.png',
      color: '#4B1E6E',
      mode: 'production',
    }],
  ],
  extra: {
    tagline: 'Together We Serve Better',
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
