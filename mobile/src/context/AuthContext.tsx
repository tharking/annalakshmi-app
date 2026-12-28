import React, {
  createContext, useCallback, useContext, useEffect, useMemo, useState,
} from 'react';
import { storage } from '../utils/storage';
import { api, ApiError, tokenStore } from '../api/client';
import type { Program, Role, User } from '../api/types';
import type { OnboardingState } from '../api/onboardingTypes';

export interface PendingSignup {
  programSlug?: string;
  shelterSlug?: string;
  /** Typed on JoinProgram before bridging to the fuller family
   * registration flow, so the bridge never loses them. */
  familyName?: string;
  yourName?: string;
}

/** Two levels only: supervisor/coordinator/admin all present as
 * Organizer; volunteer stays Volunteer. Prefer the API's
 * display_role_label when present (see roleSummary). */
export const ROLE_LABELS: Record<Role, string> = {
  admin: 'Organizer',
  supervisor: 'Organizer',
  coordinator: 'Organizer',
  volunteer: 'Volunteer',
};

/** Where an interrupted signup left off. `step` is the next thing
 * they still owe: register the family or add family members.
 * Joining a shelter is not a signup step; it happens later from
 * Home, Profile or My shelters. Home shows a "Finish setting up"
 * card from this until onboarding finishes or it is dismissed. */
export type OnboardingStep = 'family' | 'members';
export interface OnboardingResume {
  step: OnboardingStep;
  /** Shelter carried by a signup link, if any. Signup never asks
   * for one; a link shelter is joined as part of joining. */
  shelterSlug?: string;
  programSlug?: string;
  updatedAt?: string;
}
interface StoredOnboarding extends OnboardingResume { dismissed?: boolean }
const onboardingKey = (phone?: string) =>
  `annalakshmi.onboardingResume.${phone ?? 'unknown'}`;
const PENDING_SIGNUP_KEY = 'annalakshmi.pendingSignup';
/** Generic invite link (Phase 4) waiting to be redeemed. Kept
 * apart from pendingSignup so finishing onboarding (which
 * clears the signup target) never drops the invite: the token
 * is preserved through sign-in and family registration, then
 * redeemed into the Signup team. Cleared on redeem/dismiss. */
export interface PendingInvite {
  token: string;
  /** Role picked on the landing screen, if any. */
  role?: string;
}
const PENDING_INVITE_KEY = 'annalakshmi.pendingInvite';
/** Family-group invite link waiting to be confirmed. Preserved
 * through WhatsApp-code sign-in and the name step, then sent as
 * onboarding context; joining happens only on Confirm. */
export interface PendingFamilyInvite { token: string }
const PENDING_FAMILY_INVITE_KEY = 'annalakshmi.pendingFamilyInvite';
export function rolesOf(program: Program | null | undefined): Role[] {
  return program?.roles ?? (program?.my_role ? [program.my_role] : []);
}
export function roleSummary(program: Program | null | undefined): string {
  const roles = rolesOf(program);
  if (!roles.length) return 'No role yet';
  // One Organizer label even when several backend roles are held;
  // an organizer who also volunteers shows both levels.
  const labels = [...new Set(roles.map((r) => ROLE_LABELS[r]))];
  return labels.join(' · ');
}

interface AuthState {
  user: User | null;
  restoring: boolean;          // true while we check stored session on launch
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
  pendingInvite: PendingInvite | null;
  setPendingInvite: (pending: PendingInvite | null) => void;
  pendingFamilyInvite: PendingFamilyInvite | null;
  setPendingFamilyInvite: (pending: PendingFamilyInvite | null) => void;
  /** Server onboarding state, fetched on every launch/sign-in.
   * Null when the backend has no onboarding endpoint yet (older
   * backend): the legacy join flow then applies unchanged. */
  onboarding: OnboardingState | null;
  /** Apply a full state returned by a mutating onboarding call. */
  applyOnboardingState: (state: OnboardingState) => void;
  refreshOnboarding: () => Promise<OnboardingState | null>;
  /** True while the user chose "Not now"/"Continue to Home" in the
   * wizard this launch. In-memory only: the next launch fetches
   * state again and reprompts until setup is done. */
  onboardingDeferred: boolean;
  deferOnboarding: () => void;
  /** Home alert / Profile resume entry: reopen the wizard at the
   * remaining step without making it blocking. */
  resumeOnboardingWizard: () => void;
  onboardingWizardRequested: boolean;
  refreshPrograms: () => Promise<void>;
  refreshSession: () => Promise<void>;
  signInWithOtp: (phone: string, code: string) => Promise<void>;
  finishOnboarding: () => void;
  /** After a successful join API call, mark the program joined
   * locally right away so the root navigator switches to Home
   * immediately instead of waiting on (or dead-ending on) a session
   * refresh. The refresh still runs and reconciles server truth. */
  markJoinedOptimistic: (programSlug: string, brandName?: string) => void;
  /** Non-null while signup was started but not finished (and not
   * dismissed). Persisted per phone number, so signing in again on
   * this device resumes instead of silently skipping setup. */
  onboardingResume: OnboardingResume | null;
  onboardingIncomplete: boolean;
  /** Screens call this as each step is reached/completed. Merges
   * with what is stored; a shelterSlug here is also carried into
   * pendingSignup so later steps preselect it. */
  recordOnboardingProgress: (
    step: OnboardingStep, extra?: Partial<OnboardingResume>) => void;
  /** Home's resume card calls this, then navigates by `step`
   * (members -> AddMembers; family -> its JoinProgram/FamilyProfile
   * equivalent). Returns the resume info (or null). */
  resumeOnboarding: () => OnboardingResume | null;
  /** True after resumeOnboarding() until finish/dismiss. */
  onboardingResumeRequested: boolean;
  dismissOnboardingResume: () => void;
  signOut: () => Promise<void>;
  // Derived role state for the selected program. Capabilities follow
  // the role(s) held in *this* program only.
  currentRoles: Role[];
  isAdmin: boolean;
  isSupervisor: boolean;   // supervisor or admin, in current program
  isCoordinator: boolean;  // coordinates a shelter in current program
  isVolunteer: boolean;    // active volunteer membership in current program
  /** Two-level presentation for the current program. */
  isOrganizer: boolean;    // supervisor/coordinator/admin
  canManageSetup: boolean; // setup access (not a different title)
  /** Organizers can experience the simple volunteer view. Persisted
   * per number; switch back any time in Profile. View only: it
   * never changes actual access. */
  viewMode: 'organizer' | 'volunteer';
  setViewMode: (mode: 'organizer' | 'volunteer') => void;
  actualIsOrganizer: boolean;
  actualIsSupervisor: boolean;
  organizerShelterIds: string[]; // all shelters, or own shelters
  coordinatorShelterIds: string[];
  hasAnyRole: boolean;     // any role in any program
  hasFamily: boolean;
}
const AuthContext = createContext<AuthState | undefined>(undefined);
const PROGRAM_KEY = 'annalakshmi.currentProgramSlug';
const viewModeKey = (phone?: string) =>
  `annalakshmi.viewMode.${phone ?? 'unknown'}`;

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
      display_role: entry.display_role,
      display_role_label: entry.display_role_label,
      is_organizer: entry.is_organizer,
      can_manage_setup: entry.can_manage_setup,
      organizer_shelter_ids: entry.organizer_shelter_ids,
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
  const [pendingSignup, setPendingSignupState] = useState<PendingSignup>({});
  const [pendingInvite, setPendingInviteState] =
    useState<PendingInvite | null>(null);
  const [pendingFamilyInvite, setPendingFamilyInviteState] =
    useState<PendingFamilyInvite | null>(null);
  const [onboarding, setOnboarding] =
    useState<OnboardingState | null>(null);
  const [onboardingDeferred, setOnboardingDeferred] = useState(false);
  const [onboardingWizardRequested, setOnboardingWizardRequested] =
    useState(false);
  const [onboardingResume, setOnboardingResume] =
    useState<OnboardingResume | null>(null);
  const [onboardingResumeRequested, setOnboardingResumeRequested] =
    useState(false);
  const [viewMode, setViewModeState] =
    useState<'organizer' | 'volunteer'>('organizer');

  // Signup-link target (which shelter they came for) survives the
  // app being closed before sign-in, so the shelter is asked once.
  const setPendingSignup = useCallback((pending: PendingSignup) => {
    setPendingSignupState(pending);
    if (pending.programSlug || pending.shelterSlug
      || pending.familyName || pending.yourName) {
      void storage.setItemAsync(PENDING_SIGNUP_KEY, JSON.stringify(pending));
    } else {
      void storage.deleteItemAsync(PENDING_SIGNUP_KEY);
    }
  }, []);

  const setPendingInvite = useCallback((
    pending: PendingInvite | null) => {
    setPendingInviteState(pending);
    if (pending?.token) {
      void storage.setItemAsync(
        PENDING_INVITE_KEY, JSON.stringify(pending));
    } else {
      void storage.deleteItemAsync(PENDING_INVITE_KEY);
    }
  }, []);

  const setPendingFamilyInvite = useCallback((
    pending: PendingFamilyInvite | null) => {
    setPendingFamilyInviteState(pending);
    if (pending?.token) {
      void storage.setItemAsync(
        PENDING_FAMILY_INVITE_KEY, JSON.stringify(pending));
    } else {
      void storage.deleteItemAsync(PENDING_FAMILY_INVITE_KEY);
    }
  }, []);

  const applyOnboardingState = useCallback((state: OnboardingState) => {
    setOnboarding(state);
    if (state.is_complete) setOnboardingDeferred(false);
    // A resume-requested wizard stays up on its done screen until
    // Continue (finishOnboarding clears the request).
  }, []);

  const refreshOnboarding = useCallback(async () => {
    try {
      const state = await api.onboardingState();
      applyOnboardingState(state);
      return state;
    } catch {
      // Older backend without the endpoint, or offline: keep the
      // last known state and never block sign-in on this fetch.
      return null;
    }
  }, [applyOnboardingState]);

  const deferOnboarding = useCallback(() => {
    setOnboardingDeferred(true);
    setOnboardingWizardRequested(false);
  }, []);

  const resumeOnboardingWizard = useCallback(() => {
    setOnboardingDeferred(false);
    setOnboardingWizardRequested(true);
  }, []);

  const persistResume = useCallback(async (
    phone: string | undefined, value: StoredOnboarding | null) => {
    if (value) {
      await storage.setItemAsync(onboardingKey(phone), JSON.stringify(value));
    } else {
      await storage.deleteItemAsync(onboardingKey(phone));
    }
  }, []);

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
    const saved = await storage.getItemAsync(PROGRAM_KEY);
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
      void storage.setItemAsync(PROGRAM_KEY, chosen.slug);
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
    // Restore interrupted onboarding for this phone number. A family
    // that already exists means the family step is done even if the
    // app died before recording the next step.
    try {
      const raw = await storage.getItemAsync(onboardingKey(me.phone));
      const stored = raw ? JSON.parse(raw) as StoredOnboarding : null;
      if (stored && !stored.dismissed) {
        const resume: OnboardingResume = { ...stored };
        delete (resume as StoredOnboarding).dismissed;
        if (resume.step === 'family' && (me.has_family ?? me.family_id)) {
          resume.step = 'members';
        }
        // Older builds stored a 'shelter' step; that step no longer
        // exists, so such a signup is simply finished.
        if ((resume.step as string) === 'shelter') {
          setOnboardingResume(null);
          void persistResume(me.phone, null);
        } else {
          setOnboardingResume(resume);
        }
      } else {
        setOnboardingResume(null);
      }
    } catch { setOnboardingResume(null); }
    // Set user LAST: setting it earlier mounts the onboarding
    // ("Join a program") stack before programs/roles load, and the
    // root navigator then sticks on that stack.
    // Onboarding state on every launch/sign-in: blocking routes to
    // the wizard, skipped steps reprompt via Home/Profile. A
    // missing endpoint (older backend) leaves it null = legacy flow.
    try {
      setOnboarding(await api.onboardingState());
    } catch { setOnboarding(null); }
    try {
      const savedMode = await storage.getItemAsync(viewModeKey(me.phone));
      setViewModeState(savedMode === 'volunteer' ? 'volunteer' : 'organizer');
    } catch { setViewModeState('organizer'); }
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
        const rawPending = await storage.getItemAsync(PENDING_SIGNUP_KEY);
        if (rawPending) {
          try { setPendingSignupState(JSON.parse(rawPending)); } catch { /* ignore */ }
        }
        const rawInvite = await storage.getItemAsync(PENDING_INVITE_KEY);
        if (rawInvite) {
          try {
            const parsed = JSON.parse(rawInvite) as PendingInvite;
            if (parsed?.token) setPendingInviteState(parsed);
          } catch { /* ignore */ }
        }
        const rawFamilyInvite = await storage.getItemAsync(
          PENDING_FAMILY_INVITE_KEY);
        if (rawFamilyInvite) {
          try {
            const parsed = JSON.parse(
              rawFamilyInvite) as PendingFamilyInvite;
            if (parsed?.token) setPendingFamilyInviteState(parsed);
          } catch { /* ignore */ }
        }
        if (await tokenStore.get()) await loadSession();
      } catch (error) {
        // Only a real auth rejection means the token is stale. A
        // network/server failure (offline, wrong API URL in a bad
        // OTA) must keep the saved token so the next launch signs
        // back in by itself instead of forcing a new OTP.
        if (error instanceof ApiError && error.status === 401) {
          await tokenStore.clear();
        }
      }
      finally { setRestoring(false); }
    })();
  }, [loadSession]);

  const setCurrentProgram = useCallback((program: Program) => {
    setCurrentProgramState(program);
    setProgramChosen(true);
    void storage.setItemAsync(PROGRAM_KEY, program.slug);
  }, []);

  const signInWithOtp = useCallback(async (phone: string, code: string) => {
    // Never pass program_slug to OTP verify: joining a program
    // happens only after the onboarding confirmation screen.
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

  const recordOnboardingProgress = useCallback((
    step: OnboardingStep, extra: Partial<OnboardingResume> = {},
  ) => {
    setOnboardingResume((prev) => {
      const next: OnboardingResume = {
        ...prev, ...extra, step,
        shelterSlug: extra.shelterSlug ?? prev?.shelterSlug,
        programSlug: extra.programSlug ?? prev?.programSlug,
        updatedAt: new Date().toISOString(),
      };
      void persistResume(user?.phone, next);
      return next;
    });
    if (extra.shelterSlug || extra.programSlug) {
      setPendingSignupState((prev) => {
        const next = {
          programSlug: extra.programSlug ?? prev.programSlug,
          shelterSlug: extra.shelterSlug ?? prev.shelterSlug,
        };
        void storage.setItemAsync(PENDING_SIGNUP_KEY, JSON.stringify(next));
        return next;
      });
    }
  }, [persistResume, user?.phone]);

  const resumeOnboarding = useCallback(() => {
    if (onboardingResume) setOnboardingResumeRequested(true);
    return onboardingResume;
  }, [onboardingResume]);

  const dismissOnboardingResume = useCallback(() => {
    setOnboardingResumeRequested(false);
    setOnboardingResume((prev) => {
      if (prev) void persistResume(user?.phone, { ...prev, dismissed: true });
      return null;
    });
  }, [persistResume, user?.phone]);

  const finishOnboarding = useCallback(() => {
    setProgramChosen(true);
    setOnboardingDeferred(false);
    setOnboardingWizardRequested(false);
    setOnboardingResume(null);
    setOnboardingResumeRequested(false);
    void persistResume(user?.phone, null);
    setPendingSignup({});
    void refreshSession();
  }, [persistResume, refreshSession, setPendingSignup, user?.phone]);

  const markJoinedOptimistic = useCallback((
    programSlug: string, brandName?: string) => {
    const existing = programs.find((p) => p.slug === programSlug);
    const roles = [...new Set([...rolesOf(existing), 'volunteer' as Role])];
    const joined: Program = existing
      ? { ...existing, roles, my_role: existing.my_role ?? 'volunteer' }
      : { id: programSlug, slug: programSlug,
          name: brandName ?? 'Annalakshmi', brand_name: brandName,
          roles, my_role: 'volunteer' };
    setPrograms(existing
      ? programs.map((p) => (p.slug === programSlug ? joined : p))
      : [...programs, joined]);
    setCurrentProgramState(joined);
    setProgramChosen(true);
    setUser((prev) => (prev ? { ...prev, has_family: true } : prev));
    void storage.setItemAsync(PROGRAM_KEY, programSlug);
  }, [programs]);

  const setViewMode = useCallback(
    (mode: 'organizer' | 'volunteer') => {
      setViewModeState(mode);
      void storage.setItemAsync(viewModeKey(user?.phone), mode);
    }, [user?.phone]);

  const signOut = useCallback(async () => {
    await tokenStore.clear();
    setUser(null); setPrograms([]); setCurrentProgramState(null);
    setProgramChosen(false); setPendingSignup({});
    // Keep the persisted resume for this phone: signing back in
    // resumes setup. Only the in-memory copy goes.
    setOnboardingResume(null); setOnboardingResumeRequested(false);
    setOnboarding(null); setOnboardingDeferred(false);
    setOnboardingWizardRequested(false);
  }, [setPendingSignup]);

  const value = useMemo<AuthState>(() => {
    const currentRoles = rolesOf(currentProgram);
    const actualIsSupervisor = currentRoles.includes('supervisor')
      || currentRoles.includes('admin');
    const actualIsOrganizer = currentProgram?.is_organizer
      ?? currentRoles.some((r) => r !== 'volunteer');
    const volunteerView = actualIsOrganizer && viewMode === 'volunteer';
    return {
      user, restoring, programs, rolePrograms, currentProgram, programChosen,
      setCurrentProgram, pendingSignup, setPendingSignup,
      pendingInvite, setPendingInvite,
      pendingFamilyInvite, setPendingFamilyInvite,
      onboarding, applyOnboardingState, refreshOnboarding,
      onboardingDeferred, deferOnboarding, resumeOnboardingWizard,
      onboardingWizardRequested, refreshPrograms,
      refreshSession, signInWithOtp, finishOnboarding, markJoinedOptimistic,
      signOut,
      onboardingResume, onboardingIncomplete: onboardingResume !== null,
      recordOnboardingProgress, resumeOnboarding,
      onboardingResumeRequested, dismissOnboardingResume,
      currentRoles,
      viewMode: actualIsOrganizer ? viewMode : 'volunteer',
      setViewMode, actualIsOrganizer, actualIsSupervisor,
      isAdmin: !volunteerView && currentRoles.includes('admin'),
      isSupervisor: !volunteerView && actualIsSupervisor,
      isCoordinator: !volunteerView && currentRoles.includes('coordinator'),
      isVolunteer: currentRoles.includes('volunteer') || volunteerView,
      isOrganizer: !volunteerView && actualIsOrganizer,
      canManageSetup: !volunteerView && (currentProgram?.can_manage_setup
        ?? actualIsSupervisor),
      organizerShelterIds: currentProgram?.organizer_shelter_ids
        ?? currentProgram?.coordinator_shelter_ids ?? [],
      coordinatorShelterIds: currentProgram?.coordinator_shelter_ids ?? [],
      hasAnyRole: rolePrograms.length > 0,
      hasFamily: Boolean(user?.has_family ?? user?.family_id),
    };
  }, [user, restoring, programs, rolePrograms, currentProgram, programChosen,
    setCurrentProgram, pendingSignup, setPendingSignup,
    pendingInvite, setPendingInvite,
    pendingFamilyInvite, setPendingFamilyInvite,
    onboarding, applyOnboardingState, refreshOnboarding,
    onboardingDeferred, deferOnboarding, resumeOnboardingWizard,
    onboardingWizardRequested, refreshPrograms,
    refreshSession, signInWithOtp, finishOnboarding, markJoinedOptimistic,
    signOut, onboardingResume, recordOnboardingProgress, resumeOnboarding,
    onboardingResumeRequested, dismissOnboardingResume,
    viewMode, setViewMode]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
