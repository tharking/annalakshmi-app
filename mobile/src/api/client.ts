import { API_BASE_URL, tokenStore } from './base';
import { trackApiError, trackEvent } from '../utils/telemetry';
import type {
  AccessSettings, BulkInvitationsResult, BulkRemoveResult,
  Award, ChannelConfig, ChannelTestResult, ClaimEvent,
  ClaimEventAction, CoordinatorAssignment,
  DeliveryRun, DuplicatePhoneReview, DuplicateReviewAction, Family, PrivacyPreview,
  FamilyJoinRequest, FamilyMember, FamilyMergeResult,
  FamilySearchResult, HistoryImportBatch, Id,
  IncomingFamilyJoinRequest,
  ImportConfirm, ImportPreview,
  HomeSummary, HostSubmitPrefill, NudgeResult, OrphanCleanupResult,
  Menu, MetaConnectChannel, MetaConnectSelectPayload,
  MetaConnectSelectResult, MetaConnectSession, MetaConnectStart,
  MetaConnectStatus, MyHistory, MyShelterMapping, Offer, OtpVerifyResponse, Photo,
  Program, ProgramMembership, ProgramSupervisor, Recognition,
  RecognitionPublishResult, RecordableOptInStatus, Replacement, RosterRow, Shelter,
  ShelterClosureResult,
  ShelterMenuSelection, ShelterVolunteer, Shift, ShiftQueue, ShiftRole,
  AppNotification, AppNotificationsResponse,
  AutoSchedulingInfo, OfferedSignup, SignupExceptionKind, SignupExceptionResult,
  SimulationLink, SimulationLinkCreate,
  SupervisorFamily, SupervisorFamilyMember, LinkShiftResult, UnlinkShiftResult, User, VolunteerHistory,
  WhatsAppOptIn,
  WhatsAppSendBatch,
  ShiftInvitesPayload,
  InviteLink, InviteLinkLanding, InviteLinkRedeemResult,
  InviteLinkRoleIntent, SharedInviteLink, HealthUsage,
  FeedComment, FeedEvent, FeedPage, FeedPerson,
  VolunteerHoursEntry, SignupAttendance, HoursPage, HoursReport,
  FamilyDetail, ShelterDetail, ThankYouPost, ThankYouPostPatch,
  ManualSignupBody, ManualSignupResult,
} from './types';
import { normalizeThankYouPost } from '../utils/thankYouPost';
import type {
  CreateFamilyGroupBody, FamilyInvite, OnboardingContextBody,
  OnboardingInviteLanding, OnboardingProgram, OnboardingState,
  OtherFamily,
} from './onboardingTypes';

export {
  API_BASE_URL, APP_ENVIRONMENT, IS_STAGING, IS_SIMULATION_ENV,
  tokenStore,
} from './base';

/** Error with a message safe to show to the user. Never fake success.
 * `code` is the API's stable error code when sent (e.g.
 * opted_out_cannot_override, warning_confirmation_required). */
export class ApiError extends Error {
  constructor(message: string, public status?: number, public body?: unknown,
    public code?: string) {
    super(message);
  }
}

function friendlyMessage(status: number, body: unknown): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>;
    for (const key of ['detail', 'message', 'error']) {
      if (typeof b[key] === 'string') return b[key] as string;
    }
    // DRF field errors: { phone: ["..."] }. `code` is the stable
    // machine code, never the human message.
    const first = Object.entries(b).find(([key]) => key !== 'code');
    if (first) {
      const [field, value] = first;
      const text = Array.isArray(value) ? String(value[0]) : String(value);
      return `${field}: ${text}`;
    }
  }
  if (status === 401) return 'Your session has expired. Please sign in again.';
  if (status >= 500) return 'The server had a problem. Please try again shortly.';
  return `Request failed (${status}).`;
}

type Query = Record<string, string | number | boolean | undefined | null>;
function qs(query?: Query): string {
  if (!query) return '';
  const parts = Object.entries(query)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join('&')}` : '';
}

async function request<T>(path: string, options: {
  method?: string; body?: unknown; auth?: boolean; formData?: FormData;
} = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  // FormData sets its own multipart Content-Type (with boundary).
  if (!options.formData) headers['Content-Type'] = 'application/json';
  if (options.auth !== false) {
    const token = await tokenStore.get();
    if (token) headers.Authorization = `Token ${token}`; // DRF token auth
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/${path.replace(/^\//, '')}`, {
      method: options.method ?? 'GET', headers,
      body: options.formData
        ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
      signal: controller.signal,
    });
  } catch {
    throw new ApiError(
      `Could not reach the Annalakshmi server (${API_BASE_URL}). ` +
      'Check your connection and that the backend is running, then try again.');
  } finally { clearTimeout(timer); }
  const text = await response.text();
  let data: unknown = undefined;
  try { data = text ? JSON.parse(text) : undefined; } catch { /* non-JSON body */ }
  if (!response.ok) {
    trackApiError(path, response.status);
    const code = data && typeof data === 'object'
      && typeof (data as Record<string, unknown>).code === 'string'
      ? (data as Record<string, unknown>).code as string : undefined;
    throw new ApiError(
      friendlyMessage(response.status, data), response.status, data, code);
  }
  return data as T;
}

/** DRF list endpoints may return an array or a paginated {results: []}. */
function asList<T>(data: T[] | { results?: T[] }): T[] {
  if (Array.isArray(data)) return data;
  return data?.results ?? [];
}
const list = async <T>(path: string): Promise<T[]> =>
  asList(await request<T[] | { results?: T[] }>(path));
const enc = encodeURIComponent;

/** Telemetry Phase A: run the call, then queue allowlisted
 * funnel events on success only. Never alters the result. */
async function tracked<T>(
  events: Parameters<typeof trackEvent>[0][]
    | ((result: T) => Parameters<typeof trackEvent>[0][]),
  call: () => Promise<T>,
  properties?: Parameters<typeof trackEvent>[1],
): Promise<T> {
  const result = await call();
  const names = typeof events === 'function' ? events(result) : events;
  for (const name of names) trackEvent(name, properties);
  return result;
}

// One function per contract endpoint (docs/api.md + docs/roles.md).
export const api = {
  // --- Auth: phone + WhatsApp OTP only. Signing in creates a user and
  // nothing else (no family/volunteer profile is forced).
  requestOtp: (phone: string, programSlug?: string) =>
    tracked(['otp_requested'], () =>
      request<{ detail?: string; dev_code?: string; staging_demo_code?: string; test_code?: string; is_test_number?: boolean }>('auth/otp/request/', {
        method: 'POST', auth: false,
        body: { phone, ...(programSlug ? { program_slug: programSlug } : {}) },
      })),
  verifyOtp: (phone: string, code: string, programSlug?: string) =>
    tracked(['otp_verified'], () =>
      request<OtpVerifyResponse>('auth/otp/verify/', {
        method: 'POST', auth: false,
        body: { phone, code,
          ...(programSlug ? { program_slug: programSlug } : {}) },
      })),
  me: () => request<User>('auth/me/'),
  // --- Onboarding join-family wizard. Mutating calls return the
  // full state; the wizard renders next_step from the server.
  onboardingState: () => request<OnboardingState>('onboarding/state/'),
  onboardingName: (firstName: string, lastName: string) =>
    request<OnboardingState>('onboarding/name/', {
      method: 'POST',
      body: { first_name: firstName, last_name: lastName },
    }),
  onboardingPrograms: () =>
    list<OnboardingProgram>('onboarding/programs/'),
  /** Empty body = auto-assign the single/default program. A 400
   * program_required carries available_programs for the picker. */
  onboardingProgram: (programSlug?: string) =>
    request<OnboardingState>('onboarding/program/', {
      method: 'POST',
      body: programSlug ? { program_slug: programSlug } : {},
    }),
  onboardingProgramSkip: () =>
    request<OnboardingState>('onboarding/program/skip/', {
      method: 'POST', body: {},
    }),
  onboardingFamilySuggestions: () =>
    request<{ results: OtherFamily[] }>(
      'onboarding/family-suggestions/'),
  onboardingFamilySearch: (q: string) =>
    request<{ results: OtherFamily[] }>(
      `onboarding/family-search/${qs({ q })}`),
  onboardingCreateFamilyGroup: (body: CreateFamilyGroupBody) =>
    request<OnboardingState>('onboarding/family/', {
      method: 'POST', body,
    }),
  onboardingFamilySkip: () =>
    request<OnboardingState>('onboarding/family/skip/', {
      method: 'POST', body: {},
    }),
  /** Invite/program context is confirmed BEFORE joining: this only
   * records what was opened; onboardingConfirm does the joining. */
  onboardingContext: (body: OnboardingContextBody) =>
    request<OnboardingState>('onboarding/context/', {
      method: 'POST', body,
    }),
  onboardingConfirm: (role?: string) =>
    request<OnboardingState>('onboarding/confirm/', {
      method: 'POST', body: role ? { role } : {},
    }),
  /** Adult member invites someone into their own family group;
   * the link joins directly, no approval step. */
  createFamilyInvite: (body: {
    invited_name?: string; invited_phone?: string;
  } = {}) => request<FamilyInvite>('families/me/invites/', {
    method: 'POST', body,
  }),
  onboardingInviteLanding: (token: string) =>
    request<OnboardingInviteLanding>(
      `onboarding/invites/${enc(token)}/`, { auth: false }),
  // --- In-app notifications mirroring WhatsApp (same actions)
  myNotifications: () =>
    request<AppNotificationsResponse>('me/notifications/'),
  markNotificationRead: (id: Id) =>
    request<AppNotification>(`me/notifications/${enc(String(id))}/read/`,
      { method: 'POST', body: {} }),
  markAllNotificationsRead: () =>
    request<{ marked_read: number; unread_count: number }>(
      'me/notifications/read-all/', { method: 'POST', body: {} }),
  notificationAction: (id: Id, action: string) =>
    request<{ result: { action: string }; already_done: boolean;
      notification: AppNotification }>(
      `me/notifications/${enc(String(id))}/action/`,
      { method: 'POST', body: { action } }),
  notificationPreferences: () =>
    request<{ push_enabled: boolean }>('me/notifications/preferences/'),
  setNotificationPreferences: (pushEnabled: boolean) =>
    request<{ push_enabled: boolean }>('me/notifications/preferences/', {
      method: 'POST', body: { push_enabled: pushEnabled },
    }),
  registerPushDevice: (expoPushToken: string, platform: string) =>
    request<{ registered: boolean }>('me/push-devices/', {
      method: 'POST',
      body: { expo_push_token: expoPushToken, platform },
    }),
  updateMe: (body: { name?: string; show_test_families?: boolean | null }) =>
    request<User>('auth/me/', { method: 'PATCH', body }),
  uploadProfilePicture: (formData: FormData) =>
    request<User>('me/profile-picture/', { method: 'POST', formData }),
  removeProfilePicture: () =>
    request<User>('me/profile-picture/', { method: 'DELETE' }),

  // --- Claimed-volunteer self-service
  myHistory: (programSlug?: string) =>
    request<MyHistory>(`me/history/${qs({ program: programSlug })}`),
  /** Own shelter join/leave state (left shelters included,
   * joined=false). No family -> []. Optional program filter. */
  myShelterMappings: (programSlug?: string) =>
    list<MyShelterMapping>(`me/shelter-mappings/${qs({ program: programSlug })}`),
  requestPhoneChange: (newPhone: string, programSlug?: string) =>
    request<{
      detail?: string; new_phone?: string;
      dev_code?: string; staging_demo_code?: string;
      test_code?: string; is_test_number?: boolean;
    }>(
      'me/phone-change/request/', {
        method: 'POST',
        body: { new_phone: newPhone, ...(programSlug ? { program_slug: programSlug } : {}) },
      }),
  verifyPhoneChange: (code: string, programSlug?: string) =>
    request<{
      detail?: string; old_phone?: string; phone?: string;
      revoked_action_links?: number; user?: User;
    }>('me/phone-change/verify/', {
      method: 'POST',
      body: { code, ...(programSlug ? { program_slug: programSlug } : {}) },
    }),

  // --- Family profile (volunteer unit; optional for supervisor/coordinator)
  createFamily: (body: Partial<Family>) => request<Family>('families/', { method: 'POST', body }),
  /** Find an existing family by name to ask to join it. Results
   * carry no phone/address/email or children's names, and a
   * phone-like query matches nothing. */
  searchFamilies: (q: string) =>
    list<FamilySearchResult>(`families/search/${qs({ q })}`),
  requestJoinFamily: (body: {
    family_id: Id; relationship?: string; message?: string;
  }) => request<FamilyJoinRequest>('families/join-requests/', {
    method: 'POST', body,
  }),
  myFamilyJoinRequests: () =>
    list<FamilyJoinRequest>('families/join-requests/mine/'),
  withdrawFamilyJoinRequest: (requestId: Id) =>
    request<FamilyJoinRequest>(
      `families/join-requests/${enc(String(requestId))}/withdraw/`,
      { method: 'POST', body: {} }),
  /** Pending requests to join my family (adult members decide). */
  incomingFamilyJoinRequests: () =>
    list<IncomingFamilyJoinRequest>('families/me/join-requests/'),
  decideFamilyJoinRequest: (
    requestId: Id, approve: boolean, markMinor = false,
  ) => request<IncomingFamilyJoinRequest>(
    `families/join-requests/${enc(String(requestId))}/`
    + `${approve ? 'approve' : 'decline'}/`,
    { method: 'POST', body: { mark_minor: markMinor } }),
  signupAttendance: (q: { shift?: Id; year?: number; offset?: number }) =>
    request<HoursPage<SignupAttendance>>('volunteer-hours/signups/?'
      + (q.shift ? `shift=${q.shift}` : `offset=${q.offset ?? 0}${q.year ? `&year=${q.year}` : ''}`)),
  setAttended: (entryId: Id, attended: boolean) =>
    request<VolunteerHoursEntry>(`volunteer-hours/${entryId}/attendance/`,
      { method: 'POST', body: { attended } }),
  hoursReport: (year: number) =>
    request<HoursReport>(`volunteer-hours/report/?year=${year}`),
  adjustableHours: (offset = 0) =>
    request<HoursPage<VolunteerHoursEntry>>(`volunteer-hours/adjustable/?offset=${offset}`),
  adjustHours: (id: Id, hours: string, reason: string) =>
    request<VolunteerHoursEntry>(`volunteer-hours/${id}/adjust/`,
      { method: 'POST', body: { hours, reason } }),
  volunteerHours: (offset = 0) =>
    request<HoursPage<VolunteerHoursEntry> & { members: { id: Id; name: string }[] }>(
      `volunteer-hours/?offset=${offset}`),
  pendingVolunteerHours: (offset = 0) =>
    request<HoursPage<VolunteerHoursEntry>>(`volunteer-hours/pending/?offset=${offset}`),
  addVolunteerHours: (body: {
    member: Id; date: string; hours: string; description: string;
  }) => request<VolunteerHoursEntry>('volunteer-hours/', { method: 'POST', body }),
  editVolunteerHours: (id: Id, body: {
    member: Id; date: string; hours: string; description: string;
  }) => request<VolunteerHoursEntry>(`volunteer-hours/${id}/`, { method: 'PATCH', body }),
  withdrawVolunteerHours: (id: Id) =>
    request<void>(`volunteer-hours/${id}/`, { method: 'DELETE' }),
  reviewVolunteerHours: (id: Id, action: 'approve' | 'reject') =>
    request<VolunteerHoursEntry>(`volunteer-hours/${id}/${action}/`, { method: 'POST' }),
  myFamily: () => request<Family>('families/me/'),
  privacyPreview: () =>
    request<PrivacyPreview>('families/me/privacy-preview/'),
  /** One Family details landing, server-gated by viewer
   * (self / organizer / other volunteer public view). */
  familyDetail: (familyId: Id, programSlug?: string) =>
    request<FamilyDetail>(
      `families/${enc(String(familyId))}/detail/${qs({
        program: programSlug })}`),
  updateFamilyDetail: (familyId: Id, body: {
    name?: string; home_address?: string; home_zip?: string;
    zelle_handle?: string; venmo_handle?: string;
    paypal_handle?: string; payment_display_name?: string;
    program_slug?: string;
  }) => request<FamilyDetail>(
    `families/${enc(String(familyId))}/detail/`,
    { method: 'PATCH', body }),
  /** One Shelter details landing, server-gated (contact is
   * Signup-team + organizer only; issues organizer only). */
  shelterDetail: (shelterId: Id) =>
    request<ShelterDetail>(
      `shelters/${enc(String(shelterId))}/detail/`),
  updateMyFamily: (body: Partial<Family>) => request<Family>('families/me/', { method: 'PATCH', body }),
  addMember: (body: FamilyMember) => request<FamilyMember>('families/me/members/', { method: 'POST', body }),
  updateMember: (memberId: Id, body: Partial<FamilyMember>) =>
    request<FamilyMember>(`families/me/members/${memberId}/`, { method: 'PATCH', body }),
  removeMember: (memberId: Id) =>
    request<unknown>(`families/me/members/${memberId}/`, { method: 'DELETE' }),
  updateMemberConsents: (memberId: Id, body: Record<string, boolean>) =>
    request<unknown>(`families/me/members/${memberId}/consents/`, { method: 'POST', body }),

  // --- Programs & roles (program-first entry)
  myPrograms: () => list<Program>('programs/mine/'),
  publicProgram: (slug: string) =>
    request<Program>(`programs/${enc(slug)}/signup/`, { auth: false }),
  legacySignupProgram: (shelterSlug: string) =>
    request<Program>(`programs/signup-by-shelter/${enc(shelterSlug)}/`, { auth: false }),
  joinProgram: (slug: string, shelterSlug?: string) =>
    request<ProgramMembership>(`programs/${enc(slug)}/join/`, {
      method: 'POST', body: shelterSlug ? { shelter_slug: shelterSlug } : {},
    }),
  updateProgram: (slug: string, body: Partial<Program>) =>
    request<Program>(`programs/${enc(slug)}/`, { method: 'PATCH', body }),
  /** Role-first Home payload: sections only for roles held here. */
  homeSummary: (slug: string) =>
    request<HomeSummary>(`programs/${enc(slug)}/home-summary/`),
  /** Sewa Feed timeline: cursor pages, newest activity first. */
  feed: (slug: string, cursor?: string | null, pageSize = 10,
    shiftId?: Id) =>
    request<FeedPage<FeedEvent>>(
      `programs/${enc(slug)}/feed/${qs({
        cursor: cursor ?? undefined, page_size: pageSize,
        shift: shiftId ? String(shiftId) : undefined })}`),
  feedEvent: (slug: string, eventId: Id) =>
    request<FeedEvent>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/`),
  heartFeedEvent: (slug: string, eventId: Id) =>
    request<FeedEvent | { heart_count: number; hearted_by_me: boolean }>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/heart/`,
      { method: 'PUT', body: {} }),
  unheartFeedEvent: (slug: string, eventId: Id) =>
    request<FeedEvent | { heart_count: number; hearted_by_me: boolean }>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/heart/`,
      { method: 'DELETE' }),
  feedHearts: (slug: string, eventId: Id, cursor?: string | null) =>
    request<FeedPage<FeedPerson>>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/hearts/${
        qs({ cursor: cursor ?? undefined })}`),
  feedComments: (slug: string, eventId: Id, cursor?: string | null) =>
    request<FeedPage<FeedComment>>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/comments/${
        qs({ cursor: cursor ?? undefined })}`),
  addFeedComment: (slug: string, eventId: Id, body: string) =>
    request<FeedComment>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/comments/`,
      { method: 'POST', body: { body } }),
  deleteFeedComment: (slug: string, eventId: Id, commentId: Id) =>
    request<unknown>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/comments/${
        enc(String(commentId))}/`,
      { method: 'DELETE' }),
  deleteFeedEvent: (slug: string, eventId: Id) =>
    request<unknown>(
      `programs/${enc(slug)}/feed/${enc(String(eventId))}/`,
      { method: 'DELETE' }),
  /** Family turns its own volunteer invitations on/off, no organizer
   * approval; nearbyShelterId selects a nearby shelter in-flow
   * (it and its direct 10-mile neighbors get mapped). */
  /** Family profile WhatsApp toggle: on by default (sign-in /
   * welcome-no-opt-out); off stops program messages. */
  myWhatsAppMessages: (slug: string) =>
    request<{ enabled: boolean }>(
      `programs/${enc(slug)}/me/whatsapp-messages/`),
  setMyWhatsAppMessages: (slug: string, enabled: boolean) =>
    request<{ enabled: boolean; detail?: string }>(
      `programs/${enc(slug)}/me/whatsapp-messages/`, {
        method: 'POST', body: { enabled },
      }),
  setMyAutoScheduling: (slug: string, enabled: boolean,
    nearbyShelterId?: Id) =>
    request<{
      detail?: string; auto_scheduling?: AutoSchedulingInfo;
      mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
      offered_sunday?: OfferedSignup | null;
      offer_created?: boolean; offer_reason?: string | null;
      request_pending?: boolean;
    }>(`programs/${enc(slug)}/me/auto-scheduling/`, {
      method: 'POST', body: { enabled,
        // Alias sent during the backend transition so either
        // contract maps the picked nearby shelter.
        ...(nearbyShelterId ? { nearby_shelter_id: nearbyShelterId,
          main_shelter_id: nearbyShelterId } : {}) },
    }),

  // --- Program volunteers. The members list is readable by the
  // supervisor/admin and by coordinators of any shelter in the
  // program (privacy-safe, includes shelter_mappings); writes below
  // stay supervisor/admin only.
  programMembers: (slug: string) =>
    list<ProgramMembership>(`programs/${enc(slug)}/members/`),
  /** Add existing family by phone, or create a phone-only volunteer
   * (name required; no login account is created). WhatsApp opt-in:
   * whatsapp_opt_in_basis / attest_whatsapp_opt_in records the
   * supervisor attestation; no basis -> unknown, no shift messages.
   */
  addProgramMember: (slug: string, body: {
    phone: string; name?: string; family_name?: string; email?: string;
    whatsapp_opt_in_basis?: string; attest_whatsapp_opt_in?: boolean;
  }) => request<ProgramMembership & { whatsapp_opt_in?: WhatsAppOptIn }>(
    `programs/${enc(slug)}/members/`, { method: 'POST', body }),
  programMember: (slug: string, familyId: Id) =>
    request<SupervisorFamily>(`programs/${enc(slug)}/members/${familyId}/`),
  updateProgramMember: (slug: string, familyId: Id, body: Partial<{
    name: string;
    primary_name: string; primary_phone: string;
    is_demo: boolean;
  }>) => request<SupervisorFamily>(
    `programs/${enc(slug)}/members/${familyId}/`, { method: 'PATCH', body }),
  /** Organizer family-members section: add/edit/remove members.
   * One number belongs to exactly one family (409 on clash);
   * no WhatsApp message is sent when a member is added. */
  addProgramFamilyMember: (slug: string, familyId: Id, body: {
    name: string; relationship: string; phone?: string;
    is_primary?: boolean; is_minor_override?: boolean | null;
  }) => request<SupervisorFamilyMember>(
    `programs/${enc(slug)}/members/${familyId}/family-members/`,
    { method: 'POST', body }),
  updateProgramFamilyMember: (
    slug: string, familyId: Id, memberId: Id, body: Partial<{
      name: string; relationship: string; phone: string;
      is_primary: boolean; is_minor_override: boolean | null;
    }>) => request<SupervisorFamilyMember>(
    `programs/${enc(slug)}/members/${familyId}/family-members/${memberId}/`,
    { method: 'PATCH', body }),
  removeProgramFamilyMember: (
    slug: string, familyId: Id, memberId: Id) =>
    request<unknown>(
      `programs/${enc(slug)}/members/${familyId}/family-members/${memberId}/`,
      { method: 'DELETE' }),
  /** Organizer access + blocked numbers. Manage > Setup > Program
   * settings is the only place either list changes. */
  accessSettings: (slug: string) =>
    request<AccessSettings>(`programs/${enc(slug)}/access-settings/`),
  updateAccessSettings: (slug: string, body: {
    action: string;
    phone: string; name?: string;
  }) => request<AccessSettings>(
    `programs/${enc(slug)}/access-settings/`,
    { method: 'POST', body }),
  /** Soft-remove by default; hard=true only with no history (else 409). */
  removeProgramMember: (slug: string, familyId: Id, hard = false) =>
    request<unknown>(
      `programs/${enc(slug)}/members/${familyId}/${hard ? '?hard=true' : ''}`,
      { method: 'DELETE' }),
  /** Bulk turn-on volunteer invitations. Attestation mandatory:
   * organizer ticks these families agreed; skips carry reasons. */
  bulkTurnOnInvitations: (slug: string, familyIds: string[]) =>
    request<BulkInvitationsResult>(
      `programs/${enc(slug)}/members/bulk-invitations/`,
      { method: 'POST',
        body: { family_ids: familyIds, attested: true } }),
  /** Bulk soft remove only; upcoming-Signup families skipped. */
  bulkRemoveMembers: (slug: string, familyIds: string[]) =>
    request<BulkRemoveResult>(
      `programs/${enc(slug)}/members/bulk-remove/`,
      { method: 'POST', body: { family_ids: familyIds } }),
  volunteerHistory: (slug: string, familyId: Id) =>
    request<VolunteerHistory>(`programs/${enc(slug)}/members/${familyId}/history/`),
  /** Preview writes nothing; classifies create/duplicate_review/error
   * and returns the suggested attestation basis to pre-fill. The
   * attestation (basis text, or attest flag for the standard basis)
   * covers rows without their own whatsapp_opt_in_basis column. */
  importVolunteersPreview: (slug: string, csv: string, attestation?: {
    whatsapp_opt_in_basis?: string; attest_whatsapp_opt_in?: boolean;
  }) => request<ImportPreview>(
    `programs/${enc(slug)}/volunteers/import/preview/`,
    { method: 'POST', body: { csv, ...attestation } }),
  /** Confirm creates phone-only volunteers; duplicate phones queue
   * for merge review. Returns the staged welcome trial batch. */
  importVolunteersConfirm: (slug: string, csv: string, attestation?: {
    whatsapp_opt_in_basis?: string; attest_whatsapp_opt_in?: boolean;
  }) => request<ImportConfirm>(
    `programs/${enc(slug)}/volunteers/import/confirm/`,
    { method: 'POST', body: { csv, ...attestation } }),

  // --- WhatsApp guardrails (supervisor/admin)
  /** Record attested/confirmed/opted_out, or manual_only/auto for the
   * auto-scheduling level. Basis mandatory, audit-logged. Overriding
   * a STOP opt-out is 409 opted_out_cannot_override: only the
   * volunteer re-opts-in (START / confirm link / claim+consent). */
  /** Choosing auto-scheduling also requires a mapped shelter:
   * nearby_shelter_id is sent with status 'auto' (the picked
   * shelter and its direct 10-mile neighbors get mapped) and the
   * response carries the Signup offered, when one was offered. */
  recordWhatsAppOptIn: (slug: string, familyId: Id,
    status: RecordableOptInStatus, basis: string,
    nearbyShelterId?: Id) =>
    request<{
      family_id: string; whatsapp_opt_in: WhatsAppOptIn;
      auto_scheduling?: AutoSchedulingInfo;
      offer_created?: boolean; offer_reason?: string | null;
      mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
      offered_sunday?: OfferedSignup | null;
      next_offered_sunday?: OfferedSignup | null;
      last_successful_cooking_party_date?: string | null;
      auto_scheduling_eligible_from?: string | null;
      eligible_from?: string | null;
    }>(
      `programs/${enc(slug)}/members/${familyId}/whatsapp-opt-in/`,
      { method: 'POST', body: { status, basis,
        // Alias sent during the backend transition so either
        // contract maps the picked nearby shelter.
        ...(nearbyShelterId !== undefined && nearbyShelterId !== null
          ? { nearby_shelter_id: nearbyShelterId,
            main_shelter_id: nearbyShelterId } : {}) } }),
  duplicateReviews: (slug: string, status: 'open' | 'all' = 'open') =>
    list<DuplicatePhoneReview>(
      `programs/${enc(slug)}/duplicate-reviews/${qs({ status })}`),
  resolveDuplicateReview: (slug: string, reviewId: Id,
    action: DuplicateReviewAction, note?: string) =>
    request<DuplicatePhoneReview>(
      `programs/${enc(slug)}/duplicate-reviews/${reviewId}/resolve/`,
      { method: 'POST', body: { action, ...(note ? { note } : {}) } }),
  /** Staged welcome trial batches with metrics + warning state. */
  whatsappSendBatches: (slug: string) =>
    list<WhatsAppSendBatch>(`programs/${enc(slug)}/whatsapp-send-batches/`),
  /** Send the next chunk after review. Past a high-opt-out warning
   * the API requires confirm=true (else 409
   * warning_confirmation_required); who acknowledged is audit-logged.
   * Also resumes a paused batch. Never auto-sends.
   * Early override (only offered while the observation window
   * locks Continue): {override_observation_window:true,
   * override_reason} — both required, audit-logged. When the
   * warning and observation gates both apply, confirm and the
   * override are both sent; either alone is a 409. */
  continueWhatsAppBatch: (slug: string, batchId: Id, options: {
    confirm?: boolean; earlyOverride?: boolean; overrideReason?: string;
  } = {}) => request<WhatsAppSendBatch>(
    `programs/${enc(slug)}/whatsapp-send-batches/${batchId}/continue/`,
    { method: 'POST', body: {
      ...(options.confirm ? { confirm: true } : {}),
      ...(options.earlyOverride ? {
        override_observation_window: true,
        override_reason: options.overrideReason ?? '',
      } : {}),
    } }),
  pauseWhatsAppBatch: (slug: string, batchId: Id) =>
    request<WhatsAppSendBatch>(
      `programs/${enc(slug)}/whatsapp-send-batches/${batchId}/pause/`,
      { method: 'POST', body: {} }),
  /** Clean the list before resuming: remove (membership inactive +
   * queued welcomes cancelled) or mark for cleanup review. */
  cleanupWhatsAppBatch: (slug: string, batchId: Id, familyIds: Id[],
    action: 'remove' | 'mark', note?: string) =>
    request<WhatsAppSendBatch>(
      `programs/${enc(slug)}/whatsapp-send-batches/${batchId}/cleanup/`,
      { method: 'POST', body: {
        family_ids: familyIds, action, ...(note ? { note } : {}),
      } }),
  claimEvents: (slug: string, status?: string) =>
    list<ClaimEvent>(`programs/${enc(slug)}/claim-events/${qs({ status })}`),
  /** flag / clear / revoke_link (unlinks the login pending review;
   * history stays with the family, nothing is deleted). */
  claimEventAction: (slug: string, eventId: Id,
    action: ClaimEventAction, note?: string) =>
    request<ClaimEvent>(
      `programs/${enc(slug)}/claim-events/${eventId}/action/`,
      { method: 'POST', body: { action, ...(note ? { note } : {}) } }),
  recordManualSignup: (slug: string, body: ManualSignupBody) =>
    request<ManualSignupResult>(
      `programs/${enc(slug)}/signups/manual/`,
      { method: 'POST', body }),
  programRoster: (slug: string, query?: {
    from?: string; to?: string; shelter?: Id; status?: string;
  }) => list<RosterRow>(`programs/${enc(slug)}/roster/${qs(query)}`),

  // --- Channel config + tests (supervisor)
  channelConfig: (slug: string) =>
    request<ChannelConfig>(`programs/${enc(slug)}/channel-config/`),
  updateChannelConfig: (slug: string, body: Record<string, unknown>) =>
    request<ChannelConfig>(`programs/${enc(slug)}/channel-config/`,
      { method: 'PATCH', body }),
  testChannel: (slug: string, channel: 'whatsapp' | 'facebook' | 'instagram',
    confirm = false) =>
    request<ChannelTestResult>(
      `programs/${enc(slug)}/channel-config/test-${channel}/`,
      { method: 'POST', body: confirm ? { confirm: true } : {} }),

  // --- One-tap Meta connect (supervisor). Connecting stores the
  // account/token only; it never enables a channel or live posting.
  /** Start a connect session. 503 code meta_connect_not_configured
   * when the operator has not configured the Meta app yet. */
  metaConnectStart: (slug: string, channel: MetaConnectChannel) =>
    request<MetaConnectStart>(`programs/${enc(slug)}/meta-connect/start/`,
      { method: 'POST', body: { channel } }),
  metaConnectStatus: (slug: string) =>
    request<MetaConnectStatus>(`programs/${enc(slug)}/meta-connect/status/`),
  metaConnectSession: (slug: string, sessionId: string) =>
    request<MetaConnectSession>(
      `programs/${enc(slug)}/meta-connect/sessions/${enc(sessionId)}/`),
  metaConnectSelect: (slug: string, sessionId: string,
    body: MetaConnectSelectPayload) =>
    request<MetaConnectSelectResult>(
      `programs/${enc(slug)}/meta-connect/sessions/${enc(sessionId)}/select/`,
      { method: 'POST', body }),
  /** Disconnect one channel (Instagram can go on its own). Returns
   * the fresh status payload. */
  metaConnectDisconnect: (slug: string,
    channel: MetaConnectChannel | 'instagram', revoke = false) =>
    request<MetaConnectStatus>(
      `programs/${enc(slug)}/meta-connect/disconnect/`,
      { method: 'POST', body: { channel, ...(revoke ? { revoke: true } : {}) } }),

  // --- Shelters
  shelters: (programSlug?: string, includeInactive = false) =>
    list<Shelter>(`shelters/${qs({
      program: programSlug,
      include_inactive: includeInactive ? 'true' : undefined })}`),
  shelter: (id: Id) => request<Shelter>(`shelters/${id}/`),
  createShelter: (body: Partial<Shelter> & { program_slug?: string }) =>
    request<Shelter>('shelters/', { method: 'POST', body }),
  updateShelter: (id: Id, body: Partial<Shelter>) =>
    request<Shelter>(`shelters/${id}/`, { method: 'PATCH', body }),
  shelterVolunteers: (shelterId: Id) =>
    list<ShelterVolunteer>(`shelters/${shelterId}/volunteers/`),
  addShelterVolunteer: (shelterId: Id, body: {
    family_id: Id; eligible?: boolean; notes?: string;
  }) => request<ShelterVolunteer>(`shelters/${shelterId}/volunteers/`,
    { method: 'POST', body }),
  updateShelterVolunteer: (shelterId: Id, familyId: Id, body: Partial<{
    eligible: boolean; is_active: boolean; notes: string;
  }>) => request<ShelterVolunteer>(
    `shelters/${shelterId}/volunteers/${familyId}/`, { method: 'PATCH', body }),
  removeShelterVolunteer: (shelterId: Id, familyId: Id) =>
    request<unknown>(`shelters/${shelterId}/volunteers/${familyId}/`,
      { method: 'DELETE' }),
  /** Joining maps the family to this shelter and every other
   * active shelter within 10 miles of it; the response may list
   * the mapped shelters. */
  joinShelter: (shelterId: Id) =>
    request<ShelterVolunteer>(`shelters/${shelterId}/join/`,
      { method: 'POST', body: {} }),
  /** Leaving is per-shelter and sticks: auto-mapping never
   * resurrects a shelter the family left. */
  leaveShelter: (shelterId: Id) =>
    request<{ detail?: string; shelter_id?: string;
      mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[] }>(
      `shelters/${shelterId}/leave/`, { method: 'POST', body: {} }),
  shelterMenus: (shelterId: Id) =>
    list<ShelterMenuSelection>(`shelters/${shelterId}/menus/`),
  addShelterMenu: (shelterId: Id, body: {
    menu_item_id: Id; serves_override?: number | null; sort_order?: number; notes?: string;
  }) => request<ShelterMenuSelection>(`shelters/${shelterId}/menus/`,
    { method: 'POST', body }),
  updateShelterMenu: (shelterId: Id, selectionId: Id, body: Partial<{
    serves_override: number | null; sort_order: number; notes: string; is_active: boolean;
  }>) => request<ShelterMenuSelection>(
    `shelters/${shelterId}/menus/${selectionId}/`, { method: 'PATCH', body }),
  removeShelterMenu: (shelterId: Id, selectionId: Id) =>
    request<unknown>(`shelters/${shelterId}/menus/${selectionId}/`,
      { method: 'DELETE' }),

  // --- Shifts, offers, replacements
  shifts: (programSlug?: string, query?: {
    shelter?: Id; from?: string; to?: string; status?: string;
    limit?: number; offset?: number;
  }) => list<Shift>(`shifts/${qs({ program: programSlug, ...query })}`),
  shift: (id: Id) => request<Shift>(`shifts/${id}/`),
  updateHostPlan: (id: Id, body: Record<string, unknown>) =>
    request<Shift>(`shifts/${id}/host-plan/`,
      { method: 'PATCH', body }),
  teamInvites: (id: Id) =>
    request<{ pending_invite_count: number;
      host_pending_invite_count: number;
      contributor_open: boolean; delivery_open: boolean }>(
      `shifts/${id}/team-invites/`),
  inviteTeam: (id: Id, familyIds: Id[],
    role: 'contributor' | 'delivery') =>
    request<{ pending_invite_count: number; created_count: number;
      skipped: { family_id: string; reason: string }[] }>(
      `shifts/${id}/team-invites/`,
      { method: 'POST', body: { family_ids: familyIds, role } }),
  shiftActivity: (id: Id) => request<{
    activity: { id: string; kind: string; summary: string;
      actor_family?: string | null; created_at: string }[];
    message_presets: { key: string; label: string; text: string }[];
    messages_remaining_today: number; can_message_team: boolean;
  }>(`shifts/${id}/activity/`),
  messageTeam: (id: Id, preset: string) => request<{
    activity: { id: string; kind: string; summary: string;
      actor_family?: string | null; created_at: string }[];
    message_presets: { key: string; label: string; text: string }[];
    messages_remaining_today: number; can_message_team: boolean;
    sent_count: number;
  }>(`shifts/${id}/message-team/`,
    { method: 'POST', body: { preset } }),
  thankYouPreview: (id: Id) => request<{
    caption: string; can_flag_pic: boolean; note: string;
    photos: { id: string; url?: string | null;
      flagged_for_removal?: boolean }[];
  }>(`shifts/${id}/thank-you-preview/`),
  flagThankYouPic: (id: Id, photoId: Id, reason = '') =>
    request<{ caption: string; can_flag_pic: boolean;
      note: string; photos: { id: string; url?: string | null;
        flagged_for_removal?: boolean }[] }>(
      `shifts/${id}/thank-you-preview/flag-pic/`,
      { method: 'POST', body: { photo_id: photoId, reason } }),
  changeRequests: (id: Id) => request<{
    can_request: boolean; can_decide: boolean;
    change_requests: { id: string; kind: string; status: string;
      detail: string; applied: boolean;
      target_family?: string | null }[];
    decided?: { next_step?: string };
  }>(`shifts/${id}/change-requests/`),
  createChangeRequest: (id: Id, body: Record<string, unknown>) =>
    request<{ can_request: boolean; can_decide: boolean;
      change_requests: { id: string; kind: string; status: string;
        detail: string; applied: boolean;
        target_family?: string | null }[];
      decided?: { next_step?: string } }>(
      `shifts/${id}/change-requests/`,
      { method: 'POST', body }),
  decideChangeRequest: (id: Id, requestId: Id,
    decision: 'approve' | 'decline') =>
    request<{ can_request: boolean; can_decide: boolean;
      change_requests: { id: string; kind: string; status: string;
        detail: string; applied: boolean;
        target_family?: string | null }[];
      decided?: { next_step?: string } }>(
      `shifts/${id}/change-requests/${requestId}/decide/`,
      { method: 'POST', body: { decision } }),
  setHandedOver: (id: Id, handedOver = true) =>
    request<Shift>(`shifts/${id}/handed-over/`,
      { method: 'POST', body: { handed_over: handedOver } }),
  /** Months with a Signup matching the Signups filters (#79 pager). */
  shiftMonths: (programSlug?: string, query?: {
    needs?: string; mine?: string; shelter?: string; when?: string;
    has_host?: boolean; match?: 'all' | 'any';
  }) => request<{ months: string[] }>(
    `shifts/months/${qs({ program: programSlug, ...query,
      has_host: query?.has_host ? 'true' : undefined })}`),
  /** Generate upcoming Signups (all my shelters, or one shelter).
   * Also offers the soonest open Signup per shelter to the next
   * family, so callers confirm first. */
  generateSignups: (shelterId?: Id, weeks = 12, offerNext = false) =>
    request<{ created_count: number; offers?: unknown[];
      offer_reports?: {
        shelter_name: string; date: string;
        offered: { family_name: string; mapped_here: boolean;
          } | null;
        skipped: { family_name: string; reason_label: string;
          mapped_here: boolean }[];
        skipped_counts: Record<string, number>;
      }[] }>(
      'shifts/generate/', {
        method: 'POST',
        body: { weeks, offer_next: offerNext,
          ...(shelterId ? { shelter_id: shelterId } : {}) },
      }),
  createShift: (body: {
    shelter_id: Id; date: string; start_time?: string;
    meals_needed?: number; notes?: string; menu_item_ids?: Id[];
  }) => request<Shift>('shifts/create/', { method: 'POST', body }),
  /** Confirmed assignments -> 409 unless force (cancels + notifies). */
  deleteShift: (id: Id, force = false) =>
    request<unknown>(`shifts/${id}/${force ? '?force=true' : ''}`,
      { method: 'DELETE' }),
  /** groupNearby (default): a cook+delivery host also takes
   * unassigned shelters within 10 miles that Signup. */
  assignShift: (id: Id, familyId: Id, role: ShiftRole,
    groupNearby = true) =>
    request<Shift>(`shifts/${id}/assign/`,
      { method: 'POST',
        body: { family_id: familyId, role, group_nearby: groupNearby } }),
  /** Prefill incl. contributor families. */
  hostSubmitPrefill: (id: Id) =>
    request<HostSubmitPrefill>(`shifts/${id}/host-submit/`),
  /** The one Ready/Waiting queue: counts + items, ready first.
   * No date window, so old waiting Signups never fall out. */
  shiftQueue: (programSlug?: string, shelterId?: Id) =>
    request<ShiftQueue>(`shifts/queue/${qs({
      program: programSlug, shelter: shelterId })}`),
  hostSubmitSignup: (id: Id, body: {
    attendees: string; meal: string; meals_count: number;
    family_name?: string;
  }) => request<Shift>(`shifts/${id}/host-submit/`,
    { method: 'POST', body }),
  /** The one thank-you post editor payload: stored caption draft,
   * auto caption, edited-by/at, details-changed flag and photo
   * objects with consent/selection/order. familyName regenerates
   * the auto caption with the real host name (placeholder flow). */
  thankYouPost: async (id: Id, familyName?: string):
    Promise<ThankYouPost> => normalizeThankYouPost(
      await request<unknown>(`shifts/${id}/post/${qs({
        family_name: familyName?.trim() || undefined })}`), id),
  /** Store the edited caption and/or selected pics in post order,
   * or reset the caption to the auto caption. Organizer only;
   * the server rechecks consent and 409s once completed. */
  updateThankYouPost: async (id: Id, body: ThankYouPostPatch):
    Promise<ThankYouPost> => normalizeThankYouPost(
      await request<unknown>(`shifts/${id}/post/`,
        { method: 'PATCH', body }), id),
  completeSignup: (id: Id, body: {
    absent_member_ids?: string[]; family_name?: string;
  }) => request<Shift>(`shifts/${id}/complete/`,
    { method: 'POST', body }),
  undoAutoCompletion: (id: Id) =>
    request<Shift>(`shifts/${id}/post/`, {
      method: 'POST', body: { action: 'undo_auto_completion' },
    }),
  setPhotoConsent: (id: Id, consent: boolean) =>
    request<Photo>(`photos/${id}/`, {
      method: 'PATCH', body: { consent_confirmed: consent },
    }),
  markReadyWithoutPics: (id: Id, reason: string, familyName?: string) =>
    request<Shift>(`shifts/${id}/post/`, {
      method: 'POST',
      body: { action: 'mark_ready_without_pics', reason,
        ...(familyName?.trim()
          ? { family_name: familyName.trim() } : {}) },
    }),
  confirmSignupPosted: (id: Id, familyName?: string) =>
    request<Shift>(`shifts/${id}/post/`, {
      method: 'POST',
      body: familyName?.trim() ? { family_name: familyName.trim() } : {},
    }),
  unassignShift: (id: Id, role: ShiftRole) =>
    request<Shift>(`shifts/${id}/unassign/`, { method: 'POST', body: { role } }),
  /** Host/organizer: remove one shelter (linked, or the primary)
   * from a grouped Signup. It needs a family again; organizers are
   * notified. Removing the primary promotes the first linked one. */
  unlinkLinkedShift: (linkedShiftId: Id) =>
    request<UnlinkShiftResult>(`shifts/${linkedShiftId}/unlink/`,
      { method: 'POST', body: {} }),
  linkShift: (shiftId: Id, candidateShiftId: Id) =>
    request<LinkShiftResult>(`shifts/${shiftId}/link/`,
      { method: 'POST', body: { candidate_shift_id: candidateShiftId } }),
  /** Instant confirm: first family in gets the open role. */
  applyForShift: (id: Id, role: ShiftRole, message?: string) => {
    trackEvent('signup_started', { role });
    return tracked(['signup_completed'], () =>
      request<unknown>(`shifts/${id}/apply/`,
        { method: 'POST', body: { role, ...(message ? { message } : {}) } }),
      { role });
  },
  /** Organizer invite dashboard: status list + stale suggestions. */
  shiftInvites: (id: Id) =>
    request<ShiftInvitesPayload>(`shifts/${id}/invites/`),
  /** Invite several families to one Signup at once. */
  inviteFamilies: (id: Id, familyIds: Id[], role?: ShiftRole,
    overrideTerminal?: boolean) =>
    request<ShiftInvitesPayload>(`shifts/${id}/invites/`,
      { method: 'POST', body: { family_ids: familyIds,
        ...(role ? { role } : {}),
        ...(overrideTerminal ? { override_terminal: true } : {}) } }),
  /** Reminder to every pending invite (same-day guard server-side). */
  remindPendingInvites: (id: Id) =>
    request<ShiftInvitesPayload>(`shifts/${id}/invites/remind/`,
      { method: 'POST', body: {} }),
  /** Generic invite links for one Signup (organizer only).
   * Create/rotate return the one-time token + share URLs. */
  shiftInviteLinks: (id: Id) =>
    request<{ shift_id: Id; links: InviteLink[] }>(
      `shifts/${id}/invite-links/`),
  createInviteLink: (id: Id, body: {
    role_intent?: InviteLinkRoleIntent; label?: string;
    max_uses?: number;
  }) => request<InviteLink>(`shifts/${id}/invite-links/`,
    { method: 'POST', body }),
  /** One-tap share: create-or-reuse this Signup's shared link. */
  shareShiftInviteLink: (id: Id) =>
    request<SharedInviteLink>(`shifts/${id}/invite-links/share/`,
      { method: 'POST', body: {} }),
  revokeInviteLink: (linkId: Id) =>
    request<InviteLink>(`invite-links/${linkId}/revoke/`,
      { method: 'POST', body: {} }),
  rotateInviteLink: (linkId: Id) =>
    request<InviteLink>(`invite-links/${linkId}/rotate/`,
      { method: 'POST', body: {} }),
  /** Public landing: no login, safe fields only. */
  inviteLinkLanding: (token: string) =>
    request<InviteLinkLanding>(
      `invite-links/${encodeURIComponent(token)}/`,
      { auth: false }),
  redeemInviteLink: (token: string, role?: string) =>
    tracked(['invite_accepted', 'signup_completed'], () =>
      request<InviteLinkRedeemResult>(
        `invite-links/${encodeURIComponent(token)}/redeem/`,
        { method: 'POST', body: role ? { role } : {} }),
      { source: 'link', ...(role ? { role } : {}) }),
  myOffers: () => list<Offer>('offers/mine/'),
  acceptOffer: (id: Id, role?: string) =>
    tracked(['invite_accepted', 'signup_completed'], () =>
      request<Offer>(`offers/${id}/accept/`,
        { method: 'POST', body: role ? { role } : {} }),
      role ? { role } : undefined),
  declineOffer: (id: Id) =>
    tracked(['invite_skipped'], () =>
      request<{ offer: Offer; alternates: Shift[]; detail: string }>(`offers/${id}/decline/`, { method: 'POST', body: { skip: true } })),
  alternates: (id: Id, offset: number) =>
    request<{alternates: Shift[]; next_offset: number; has_more: boolean}>(`offers/${id}/alternates/?offset=${offset}`),
  chooseAlternate: (id: Id, shiftId: Id) =>
    tracked(['alternate_date_picked', 'signup_completed'], () =>
      request<Offer>(`offers/${id}/choose-alternate/`,
        { method: 'POST', body: { shift_id: shiftId } })),
  requestReplacement: (offerId: Id, note?: string, candidateFamilyIds?: Id[]) =>
    request<{ detail: string }>(`offers/${offerId}/request-replacement/`,
      { method: 'POST', body: { ...(note ? { note } : {}), candidate_family_ids: candidateFamilyIds ?? [] } }),
  replacements: (programSlug?: string, status = 'open') =>
    list<Replacement>(`replacements/${qs({ program: programSlug, status })}`),
  claimReplacement: (id: Id) =>
    request<Replacement>(`replacements/${id}/claim/`, { method: 'POST', body: {} }),
  confirmReplacement: (id: Id) =>
    request<Replacement>(`replacements/${id}/confirm/`, { method: 'POST', body: {} }),
  declineReplacementClaim: (id: Id) =>
    request<Replacement>(`replacements/${id}/decline-claim/`, { method: 'POST', body: {} }),
  cancelReplacement: (id: Id) =>
    request<Replacement>(`replacements/${id}/cancel/`, { method: 'POST', body: {} }),

  // --- Menus, delivery, photos
  /** Staging/local-only WhatsApp simulation links: mint (URL shown
   * once), list metadata, revoke. Backend 404s in production. */
  createSimulationLink: (body: SimulationLinkCreate) =>
    request<SimulationLink>('simulation-links/', { method: 'POST', body }),
  simulationLinks: (programSlug?: string) =>
    list<SimulationLink>(`simulation-links/${qs({ program: programSlug })}`),
  revokeSimulationLink: (id: Id) =>
    request<SimulationLink>(`simulation-links/${id}/revoke/`,
      { method: 'POST', body: {} }),
  menus: (shiftId?: Id) => list<Menu>(`menus/${qs({ shift: shiftId })}`),
  createMenuItem: (body: {
    name: string; category: string; description?: string; shift_id?: Id;
    serves?: number; ingredients?: string; supplies?: string;
    prep_steps?: string; prep_time_minutes?: number;
  }) => request<Menu>('menus/', { method: 'POST', body }),
  setSignupMenu: (id: Id, body: {
    menu_text?: string;
    menu_item_ids?: Id[]; custom_menu?: string; custom_serves?: number;
    menu_mode?: 'unset' | 'in_app' | 'outside_app';
  }) =>
    tracked(['menu_set'], () =>
      request<Shift>(`shifts/${id}/menu/`, { method: 'POST', body })),
  claimSupply: (id: Id, lineKey: string, quantity: string) =>
    tracked(['supply_claimed'], () =>
      request<Shift>(`shifts/${id}/supplies/claims/`,
        { method: 'POST', body: { line_key: lineKey, quantity } })),
  supplyClaimAction: (id: Id, claimId: string,
    action: 'release' | 'brought' | 'claimed') =>
    request<Shift>(`shifts/${id}/supplies/claims/${claimId}/`,
      { method: 'POST', body: { action } }),
  setSupplyList: (id: Id, lines: string[]) =>
    request<Shift>(`shifts/${id}/supplies/`, { method: 'POST', body: { lines } }),
  setSupplyCheck: (id: Id, key: string, checked: boolean) =>
    request<Shift>(`shifts/${id}/supplies/`,
      { method: 'POST', body: { key, checked } }),
  myDeliveryRuns: () => list<DeliveryRun>('delivery-runs/mine/'),
  updateDeliveryStatus: (id: Id, status: string) =>
    request<DeliveryRun>(`delivery-runs/${id}/status/`, { method: 'PATCH', body: { status } }),
  photos: (query?: { shift?: Id; delivery_run?: Id }) =>
    list<Photo>(`photos/${qs(query)}`),
  uploadPhoto: (formData: FormData) =>
    tracked(['photo_uploaded'], () =>
      request<Photo>('photos/', { method: 'POST', formData })),
  deletePhoto: (id: Id) =>
    request<unknown>(`photos/${id}/`, { method: 'DELETE' }),
  nudgeOffer: (id: Id) =>
    request<Offer & { detail?: string; blocked_reason?: string | null }>(
      `offers/${id}/nudge/`, { method: 'POST', body: {} }),
  withdrawOffer: (id: Id) =>
    request<Offer & { detail?: string }>(
      `offers/${id}/withdraw/`, { method: 'POST', body: {} }),

  // --- Recognition & awards
  recognition: (programSlug?: string) => list<Recognition>(
    `recognition/${qs({ program: programSlug })}`),
  recognitionQueue: (query?: { shelter?: Id; status?: string }) =>
    list<Recognition>(`recognition/queue/${qs(query)}`),
  updateRecognition: (id: Id, body: { title?: string; body?: string; signup_url?: string }) =>
    request<Recognition>(`recognition/${id}/`, { method: 'PATCH', body }),
  approveRecognition: (id: Id) =>
    request<Recognition>(`recognition/${id}/approve/`, { method: 'POST', body: {} }),
  rejectRecognition: (id: Id, reason?: string) =>
    request<Recognition>(`recognition/${id}/reject/`,
      { method: 'POST', body: reason ? { reason } : {} }),
  publishRecognition: (id: Id) =>
    request<RecognitionPublishResult>(`recognition/${id}/publish/`,
      { method: 'POST', body: {} }),
  awards: async (shelterId?: Id, programSlug?: string): Promise<Award[]> => {
    const data = await request<{ awards?: Award[] } | Award[]>(
      `awards/${qs({ shelter: shelterId, program: programSlug })}`);
    return Array.isArray(data) ? data : (data.awards ?? []);
  },
  generateRecognition: (programSlug?: string) =>
    request<Recognition[]>('recognition/generate/', {
      method: 'POST',
      body: programSlug ? { program_slug: programSlug } : {},
    }),

  // --- Waiting-for-pics chase + Signup exceptions (organizer)
  nudgeWaitingForPics: (shiftId: Id, force = false) =>
    request<NudgeResult>(`shifts/${shiftId}/nudge/`, {
      method: 'POST', body: force ? { force: true } : {},
    }),
  shiftException: (shiftId: Id, kind: SignupExceptionKind, note?: string) =>
    request<SignupExceptionResult>(`shifts/${shiftId}/exception/`, {
      method: 'POST', body: { kind, ...(note?.trim() ? { note: note.trim() } : {}) },
    }),
  shelterClosure: (shelterId: Id, note?: string) =>
    request<ShelterClosureResult>(`shelters/${shelterId}/closure/`, {
      method: 'POST',
      body: { cancel_upcoming: true, deactivate: true,
        ...(note?.trim() ? { note: note.trim() } : {}) },
    }),

  // --- History (past meals) import: preview -> confirm
  historyImports: (programSlug?: string) =>
    list<HistoryImportBatch>(`imports/${qs({ program_slug: programSlug })}`),
  historyImportPreview: (csv: string, programSlug?: string,
    filename?: string) =>
    request<HistoryImportBatch>('imports/', {
      method: 'POST',
      body: { csv, ...(programSlug ? { program_slug: programSlug } : {}),
        ...(filename ? { filename } : {}) },
    }),
  historyImportConfirm: (batchId: Id) =>
    request<HistoryImportBatch>(`imports/${batchId}/approve/`,
      { method: 'POST', body: {} }),

  // --- Family cleanup (supervisor): merge + orphan cleanup
  familyMerge: (slug: string, survivingFamilyId: Id,
    absorbedFamilyId: Id, confirm = false) =>
    request<FamilyMergeResult>(`programs/${slug}/families/merge/`, {
      method: 'POST',
      body: { surviving_family_id: survivingFamilyId,
        absorbed_family_id: absorbedFamilyId, confirm },
    }),
  orphanCleanup: (slug: string, mode: 'dry-run' | 'run') =>
    request<OrphanCleanupResult>(
      `programs/${slug}/families/orphan-cleanup/`,
      { method: 'POST', body: { mode } }),

  // --- Telemetry Phase A organizer dashboard (aggregates only)
  healthUsage: (days: 7 | 30 = 7, shelterId?: Id) =>
    request<HealthUsage>(
      `organizer/health-usage/${qs({ days, shelter_id: shelterId })}`),
};
