import React, {
  createContext, useCallback, useContext, useEffect, useMemo, useState,
} from 'react';
import * as SecureStore from 'expo-secure-store';
import { api, tokenStore } from '../api/client';
import type { Program, Role, User } from '../api/types';

export interface PendingSignup {
  programSlug?: string;
  shelterSlug?: string;
}

export const ROLE_LABELS: Record<Role, string> = {
  admin: 'Admin',
  supervisor: 'Program Supervisor',
  coordinator: 'Shelter Coordinator',
  volunteer: 'Volunteer',
};
export function rolesOf(program: Program | null | undefined): Role[] {
  return program?.roles ?? (program?.my_role ? [program.my_role] : []);
}
export function roleSummary(program: Program | null | undefined): string {
  const roles = rolesOf(program);
  return roles.length ? roles.map((r) => ROLE_LABELS[r]).join(' · ') : 'No role yet';
}

interface AuthState {
  user: User | null;
  restoring: boolean;          // true while we check SecureStore on launch
  /** Programs from programs/mine (roles attached). May include the
   * default program with no roles for a brand-new user. */
  programs: Program[];
  /** Programs where the user actually holds a role/membership. */
  rolePrograms: Program[];
  currentProgram: Program | null;
  /** True once a program is settled for this session (auto-selected
   * single program, restored saved choice, or picked on the
   * program-selection screen). Multiple programs + not chosen means
   * the selection screen is the first step after login. */
  programChosen: boolean;
  setCurrentProgram: (program: Program) => void;
  pendingSignup: PendingSignup; // from a signup link: which program to join
  setPendingSignup: (pending: PendingSignup) => void;
  refreshPrograms: () => Promise<void>;
  refreshSession: () => Promise<void>;
  signInWithOtp: (phone: string, code: string) => Promise<void>;
  finishOnboarding: () => void;
  signOut: () => Promise<void>;
  // Derived role state for the selected program. Capabilities follow
  // the role(s) held in *this* program only.
  currentRoles: Role[];
  isAdmin: boolean;
  isSupervisor: boolean;   // supervisor or admin, in current program
  isCoordinator: boolean;  // coordinates a shelter in current program
  isVolunteer: boolean;    // active volunteer membership in current program
  coordinatorShelterIds: string[];
  hasAnyRole: boolean;     // any role in any program
  hasFamily: boolean;
}
const AuthContext = createContext<AuthState | undefined>(undefined);
const PROGRAM_KEY = 'annalakshmi.currentProgramSlug';

/** auth/me programs carry roles/my_role/coordinator_shelter_ids.
 * program_roles only fills gaps (and covers programs/mine being
 * unreachable), never overwrites role info auth/me already sent. */
function programsFromMe(user: User): Program[] {
  const bySlug = new Map<string, Program>();
  for (const p of user.programs ?? []) bySlug.set(p.slug, { ...p });
  for (const entry of user.program_roles ?? []) {
    const existing = bySlug.get(entry.program_slug);
    if (existing && rolesOf(existing).length) continue;
    bySlug.set(entry.program_slug, {
      id: entry.program_id, name: entry.program_name, slug: entry.program_slug,
      ...existing,
      roles: entry.roles, my_role: entry.roles[0] ?? null,
      coordinator_shelter_ids: entry.coordinator_shelter_ids,
    });
  }
  return [...bySlug.values()];
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [programs, setPrograms] = useState<Program[]>([]);
  const [currentProgram, setCurrentProgramState] = useState<Program | null>(null);
  const [programChosen, setProgramChosen] = useState(false);
  const [pendingSignup, setPendingSignup] = useState<PendingSignup>({});

  const rolePrograms = useMemo(
    () => programs.filter((p) => rolesOf(p).length > 0), [programs]);

  /** Apply a fresh programs list. `forceSelection` (fresh login with
   * several role programs) makes the selection screen the first step;
   * otherwise a saved/single choice is auto-selected and persisted. */
  const applyPrograms = useCallback(async (
    list: Program[], opts: { forceSelection?: boolean } = {},
  ) => {
    setPrograms(list);
    const withRoles = list.filter((p) => rolesOf(p).length > 0);
    const saved = await SecureStore.getItemAsync(PROGRAM_KEY);
    const savedProgram = withRoles.find((p) => p.slug === saved);
    if (withRoles.length > 1 && opts.forceSelection) {
      // Pre-select the saved program, but the user confirms the choice.
      setCurrentProgramState(savedProgram ?? withRoles[0]);
      setProgramChosen(false);
      return;
    }
    const chosen = savedProgram
      ?? (withRoles.length === 1 ? withRoles[0] : undefined)
      ?? withRoles.find((p) => p.is_default) ?? withRoles[0]
      // No roles anywhere: keep the default/pending program in view so
      // the join-program path has a target.
      ?? list.find((p) => p.is_default) ?? list[0] ?? null;
    setCurrentProgramState(chosen);
    setProgramChosen(withRoles.length <= 1 || Boolean(savedProgram));
    if (chosen && withRoles.length > 0) {
      void SecureStore.setItemAsync(PROGRAM_KEY, chosen.slug);
    }
  }, []);

  const loadSession = useCallback(async (
    opts: { forceSelection?: boolean } = {},
  ): Promise<User> => {
    const me = await api.me();
    let list: Program[];
    try {
      list = await api.myPrograms();
      // Merge any role info programs/mine might miss from auth/me.
      const fallback = programsFromMe(me);
      list = list.map((p) => {
        if (rolesOf(p).length) return p;
        const fb = fallback.find((f) => f.slug === p.slug);
        return fb && rolesOf(fb).length ? { ...p, roles: fb.roles, my_role: fb.my_role, coordinator_shelter_ids: fb.coordinator_shelter_ids } : p;
      });
      for (const fb of fallback) {
        if (rolesOf(fb).length && !list.some((p) => p.slug === fb.slug)) list.push(fb);
      }
    } catch {
      list = programsFromMe(me);
    }
    await applyPrograms(list, opts);
    // Set user LAST: setting it earlier mounts the onboarding
    // ("Join a program") stack before programs/roles load, and the
    // root navigator then sticks on that stack.
    setUser(me);
    return me;
  }, [applyPrograms]);

  const refreshSession = useCallback(async () => {
    try { await loadSession(); } catch { /* screens show their own errors */ }
  }, [loadSession]);
  const refreshPrograms = refreshSession;

  useEffect(() => {
    (async () => {
      try {
        if (await tokenStore.get()) await loadSession();
      } catch { await tokenStore.clear(); } // stale token: start signed out
      finally { setRestoring(false); }
    })();
  }, [loadSession]);

  const setCurrentProgram = useCallback((program: Program) => {
    setCurrentProgramState(program);
    setProgramChosen(true);
    void SecureStore.setItemAsync(PROGRAM_KEY, program.slug);
  }, []);

  const signInWithOtp = useCallback(async (phone: string, code: string) => {
    const result = await api.verifyOtp(phone, code);
    await tokenStore.set(result.token);
    // Do not setUser(result.user) here: loadSession sets the user last,
    // after programs/roles are applied (see loadSession).
    // Program-first: auth/me programs carry roles; programs/mine confirms.
    // Several programs -> selection screen first; one -> auto-select.
    // A supervisor/coordinator with no family goes straight to their
    // capabilities; no family registration wall.
    await loadSession({ forceSelection: true });
  }, [loadSession]);

  const finishOnboarding = useCallback(() => {
    setProgramChosen(true);
    void refreshSession();
  }, [refreshSession]);

  const signOut = useCallback(async () => {
    await tokenStore.clear();
    setUser(null); setPrograms([]); setCurrentProgramState(null);
    setProgramChosen(false); setPendingSignup({});
  }, []);

  const value = useMemo<AuthState>(() => {
    const currentRoles = rolesOf(currentProgram);
    return {
      user, restoring, programs, rolePrograms, currentProgram, programChosen,
      setCurrentProgram, pendingSignup, setPendingSignup, refreshPrograms,
      refreshSession, signInWithOtp, finishOnboarding, signOut,
      currentRoles,
      isAdmin: currentRoles.includes('admin'),
      isSupervisor: currentRoles.includes('supervisor') || currentRoles.includes('admin'),
      isCoordinator: currentRoles.includes('coordinator'),
      isVolunteer: currentRoles.includes('volunteer'),
      coordinatorShelterIds: currentProgram?.coordinator_shelter_ids ?? [],
      hasAnyRole: rolePrograms.length > 0,
      hasFamily: Boolean(user?.has_family ?? user?.family_id),
    };
  }, [user, restoring, programs, rolePrograms, currentProgram, programChosen,
    setCurrentProgram, pendingSignup, refreshPrograms, refreshSession,
    signInWithOtp, finishOnboarding, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
