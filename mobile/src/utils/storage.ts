import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

/**
 * Platform key-value storage with the SecureStore async shape.
 * Native: expo-secure-store (Keychain/Keystore).
 * Web: localStorage (expo-secure-store has no web implementation;
 * importing it there crashes the bundle at startup). The auth token
 * on web therefore lives in localStorage — acceptable for the
 * staging web app; revisit before any production web launch.
 */
const isWeb = Platform.OS === 'web';

export const storage = {
  async getItemAsync(key: string): Promise<string | null> {
    if (isWeb) {
      try { return window.localStorage.getItem(key); } catch { return null; }
    }
    try { return await SecureStore.getItemAsync(key); } catch { return null; }
  },
  async setItemAsync(key: string, value: string): Promise<void> {
    if (isWeb) {
      try { window.localStorage.setItem(key, value); } catch { /* private mode */ }
      return;
    }
    try { await SecureStore.setItemAsync(key, value); } catch { /* keychain unavailable */ }
  },
  async deleteItemAsync(key: string): Promise<void> {
    if (isWeb) {
      try { window.localStorage.removeItem(key); } catch { /* ignore */ }
      return;
    }
    try { await SecureStore.deleteItemAsync(key); } catch { /* ignore */ }
  },
};
