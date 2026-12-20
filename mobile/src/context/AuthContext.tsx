import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, tokenStore } from '../api/client';
import type { User } from '../api/types';

interface AuthState {
  user: User | null;
  restoring: boolean;          // true while we check SecureStore on launch
  needsOnboarding: boolean;    // brand-new user: family registration first
  signInWithOtp: (phone: string, code: string) => Promise<void>;
  finishOnboarding: () => void;
  signOut: () => Promise<void>;
}
const AuthContext = createContext<AuthState | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [needsOnboarding, setNeedsOnboarding] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        if (await tokenStore.get()) setUser(await api.me());
      } catch { await tokenStore.clear(); } // stale token: start signed out
      finally { setRestoring(false); }
    })();
  }, []);

  const signInWithOtp = useCallback(async (phone: string, code: string) => {
    const result = await api.verifyOtp(phone, code);
    await tokenStore.set(result.token);
    setNeedsOnboarding(result.is_new_user);
    setUser(result.user);
  }, []);
  const finishOnboarding = useCallback(() => setNeedsOnboarding(false), []);
  const signOut = useCallback(async () => {
    await tokenStore.clear(); setUser(null); setNeedsOnboarding(false);
  }, []);
  const value = useMemo(() => ({ user, restoring, needsOnboarding, signInWithOtp, finishOnboarding, signOut }),
    [user, restoring, needsOnboarding, signInWithOtp, finishOnboarding, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
