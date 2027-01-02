// Types mirror the Django REST API serializers (see docs/api.md and
// docs/roles.md). Role model: program-first; user != volunteer. A login
// user may supervise/coordinate with no family/volunteer profile at all.
export type Id = number | string;

/** Roles a user can hold *in one program* (same person, different
 * roles per program). Highest first, as the API returns them. */
/** Backend permission roles. Presentation is two levels only:
 * supervisor/coordinator/admin present as Organizer (see
 * DisplayRole); label UI from display_role_label, never from Role. */
export type Role = 'admin' | 'supervisor' | 'coordinator' | 'volunteer';
export type DisplayRole = 'organizer' | 'volunteer';
export type ShiftRole = 'cook' | 'contributor' | 'delivery' | 'cook_delivery';

export interface Program {
  id: Id; name: string; slug: string; description?: string; city?: string;
  region?: string; brand_name?: string; tagline?: string; logo_url?: string;
  is_active?: boolean; is_default?: boolean; signup_url?: string;
  shelter_count?: number; member_family_count?: number;
  /** Highest role in this program (auth/me programs + programs/mine). */
  my_role?: Role | null;
  /** Every role held in this program, highest first. */
  roles?: Role[];
  /** Shelters this user coordinates in this program (string ids). */
  coordinator_shelter_ids?: string[];
  /** Two-level presentation: Organizer vs Volunteer. */
  display_role?: DisplayRole | null;
  display_role_label?: string | null;
  is_organizer?: boolean;
  /** Setup access (shelters/upload/channels): the one functional
   * difference between organizers; not a different title. */
  can_manage_setup?: boolean;
  /** Organizer shelter scope: all shelters with setup access,
   * own shelters otherwise. */
  organizer_shelter_ids?: string[];
  shelters?: Shelter[]; selected_shelter_slug?: string;
  /** Organizer auto-scheduling defaults (family overrides win). */
  auto_scheduling_enabled?: boolean;
  test_phone_numbers?: string[];
}

/** One entry of auth/me `program_roles`. */
export interface ProgramRoleEntry {
  program_id: string; program_slug: string; program_name: string;
  roles: Role[]; coordinator_shelter_ids: string[];
  is_supervisor: boolean; is_coordinator: boolean;
  is_volunteer: boolean; is_admin: boolean;
  display_role: DisplayRole | null; display_role_label: string | null;
  is_organizer: boolean; can_manage_setup: boolean;
  organizer_shelter_ids: string[];
}

export interface User {
  id: Id; phone?: string; name?: string; is_coordinator?: boolean;
  is_organizer?: boolean;
  is_admin?: boolean; is_staff?: boolean; role?: string;
  /** Null for a supervisor/coordinator with no volunteer profile. */
  family_id?: string | null; has_family?: boolean;
  profile_setup_needed?: boolean; profile_setup_reasons?: string[];
  programs?: Program[]; supervised_program_slugs?: string[];
  program_roles?: ProgramRoleEntry[];
  volunteer_program_slugs?: string[];
  /** Optional upload shown in in-app bubbles; null = character. */
  profile_picture_url?: string | null;
  /** Debug: explicit choice; null = auto (ON only for test-account
   * logins, OFF for real numbers). Effective is server-resolved. */
  show_test_families?: boolean | null;
  show_test_families_effective?: boolean;
}

export interface Shelter {
  id: Id; name: string; slug?: string; address?: string; city?: string; area?: string;
  latitude?: number | null; longitude?: number | null;
  meals_needed?: number; notes?: string; dropoff_instructions?: string;
  is_active?: boolean;
  address_missing?: boolean;
  contact_name?: string; contact_phone?: string;
  program?: Id; program_slug?: string; program_name?: string;
  /** Families auto-mapped from nearby shelters on create/edit,
   * when the API reports it. */
  added_family_count?: number;
  families_added_from_nearby?: number;
  nearby_families_added?: number;
  mapped_family_count?: number;
}

/** Privacy-safe family view used in lists (no phone/address/DOB). */
export interface PublicFamily {
  id: Id | null; name: string; member_count?: number;
  is_test_family?: boolean;
  /** Primary adult's profile picture; null = character placeholder. */
  avatar_url?: string | null;
}

/** One shelter mapping inside a program-member row (this program
 * only; inactive/left rows included, flagged by is_active). */
export interface ProgramMemberShelterMapping {
  id: string; shelter_id: string; shelter_name: string;
  shelter_slug?: string; eligible: boolean;
  is_active: boolean; source?: string;
}

/** Assign-time fairness, one shape on pool / asks / shelter
 * volunteers / claimed replacements. */
export interface Fairness {
  last_served?: string | null;
  services_last_12m?: number; services_12m?: number;
  days_since_last_served?: number | null;
  never_served?: boolean;
  target_services_per_year?: number;
  has_upcoming_accepted_shift?: boolean;
  mapped_here?: boolean;
}

/** Privacy-safe program volunteer row from GET programs/<slug>/members/
 * (supervisor/admin, or a coordinator of any shelter in the program,
 * read-only). No phone/email/DOB/social/address: a coordinator needing
 * a phone uses their own shelter's volunteer-mapping list. */
export interface ProgramMembership {
  id: Id; program?: Id; program_slug?: string;
  family?: PublicFamily; family_id?: string; family_name?: string;
  role?: string; status?: string; membership_status?: string;
  shelter_mappings?: ProgramMemberShelterMapping[];
  /** Guardrails: opt-in status + scheduling mode on list rows
   * (basis/attester/welcome-batch detail is supervisor detail-only). */
  whatsapp_opt_in_status?: WhatsAppOptInStatus;
  whatsapp_scheduling_mode?: SchedulingMode;
  /** Present only if the API sends the full payload on a list row. */
  whatsapp_opt_in?: WhatsAppOptIn;
  auto_scheduling?: AutoSchedulingInfo | null;
  mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
  offered_sunday?: OfferedSignup | null;
  joined_via?: string; created_at?: string; updated_at?: string;
  /** Assign-time fairness (nested object from the API); flat
   * fields kept defensive. Absent both: computed from awards +
   * Signups in useVolunteerPool. */
  fairness?: Fairness;
  member_names?: string[];
  member_phones?: string[];
  is_organizer?: boolean;
  auto_scheduling_on?: boolean;
  auto_scheduling_requested?: boolean;
  /** Live Signup invites (any source) waiting on this family. */
  pending_invite_count?: number;
  /** Debug viewers only: host is a test family. */
  host_is_test_family?: boolean;
  is_test_family?: boolean;
  is_blocked?: boolean;
  past_cook_photos?: PastCookPhoto[];
  services_last_12m?: number; total_services?: number;
  last_served?: string | null; next_assigned?: string | null;
  upcoming_assignments?: number; fairness_note?: string;
}

/** One family member in the organizer volunteer detail.
 * No date of birth is ever sent to organizers. */
export interface SupervisorFamilyMember {
  id: Id; name: string; relationship: string; phone: string;
  phone_verified: boolean; is_primary: boolean; is_minor: boolean;
  is_minor_override?: boolean | null; has_login: boolean;
  /** Organizer-only payload: this number sees the organizer view. */
  is_organizer?: boolean;
  profile_details_source?: string;
}

/** Supervisor view of one volunteer family (privacy-safe contact fields). */
export interface PastCookPhoto {
  url: string; date?: string | null; caption?: string;
}

export interface SupervisorFamily {
  family_id: string; name: string;
  primary_name?: string; primary_phone?: string; member_count?: number;
  members?: SupervisorFamilyMember[];
  membership_status?: string | null; joined_via?: string | null;
  is_active?: boolean;
  is_demo?: boolean;
  whatsapp_opt_in?: WhatsAppOptIn;
  auto_scheduling?: AutoSchedulingInfo | null;
  mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
  offered_sunday?: OfferedSignup | null;
  next_offered_sunday?: OfferedSignup | null;
  last_successful_cooking_party_date?: string | null;
  auto_scheduling_eligible_from?: string | null;
  eligible_from?: string | null;
  shelter_mappings?: ProgramMemberShelterMapping[];
  past_cook_photos?: PastCookPhoto[];
}

/* --- WhatsApp guardrails (docs/roles.md, docs/api.md) --- */

/** unknown: no basis, no shift messages. attested: supervisor attested
 * the existing volunteer agreed. confirmed: volunteer confirmed.
 * opted_out: LEAVE/STOP — a supervisor can never override STOP. */
export type WhatsAppOptInStatus =
  | 'unknown' | 'attested' | 'confirmed' | 'opted_out';
/** Two-level opt-out: auto (offer messages) vs manual_only (MANUAL —
 * no volunteer invitations offers; manual picking + confirmations kept).
 * Program opt-out is status opted_out + inactive membership. */
export type SchedulingMode = 'auto' | 'manual_only';
/** Volunteer invitations are off by default for every volunteer. An
 * organizer or the family explicitly enables it; turning it on
 * requires at least one mapped shelter (select a nearby shelter
 * and its direct 10-mile neighbors are mapped too). */
/** The Signup currently offered to a family by auto-scheduling. */
export interface OfferedSignup {
  shift_id?: Id; date?: string; start_time?: string | null;
  shelter_id?: Id; shelter_name?: string; status?: string;
}
/** Auto-scheduling state. The family or an organizer sets the
 * mode and selects a nearby shelter. No gap/cap/
 * cooldown knobs (Phase 2): families sort by days since last
 * Signup; eligible_from is always null. */
export interface AutoSchedulingInfo {
  scheduling_mode?: SchedulingMode;
  auto_scheduling_enabled?: boolean;
  auto_scheduling_opted_out?: boolean;
  auto_scheduling_requested?: boolean;
  auto_scheduling_requested_at?: string | null;
  mapped_shelter_ids?: Id[];
  mapped_shelter_names?: string[];
  offered_sunday?: OfferedSignup | null;
  next_offered_sunday?: OfferedSignup | null;
  last_successful_cooking_party_date?: string | null;
  last_cooking_party_date?: string | null;
  auto_scheduling_eligible_from?: string | null;
  eligible_from?: string | null;
  eligibility_date?: string | null;
  config?: AutoSchedulingConfig;
  program_auto_scheduling_enabled?: boolean;
}

export interface AutoSchedulingConfig {
  program_enabled?: boolean;
}
export type OptInStrictness = 'attestation_allowed' | 'confirmation_required';
/** What a supervisor may record via whatsapp-opt-in/ (basis mandatory). */
export type RecordableOptInStatus =
  | 'attested' | 'confirmed' | 'opted_out' | 'manual_only' | 'auto';

export interface WelcomeBatchState {
  batch_id: string; batch_status: WhatsAppBatchStatus;
  welcome_status: string; outcome: string; cleanup_marked: boolean;
}

/** Full supervisor opt-in payload (member detail / opt-in record). */
export interface WhatsAppOptIn {
  status: WhatsAppOptInStatus; basis?: string; source?: string;
  recorded_by_name?: string | null;
  recorded_by_phone?: string | null; recorded_at?: string | null;
  opted_out_at?: string | null; intro_sent_at?: string | null;
  auto_scheduling_enabled?: boolean;
  auto_scheduling_opted_out?: boolean;
  auto_scheduling_requested?: boolean;
  auto_scheduling_requested_at?: string | null;
  scheduling_mode?: SchedulingMode;
  auto_scheduling_changed_at?: string | null;
  auto_scheduling_source?: string;
  mapped_shelter_ids?: Id[];
  mapped_shelter_names?: string[];
  offered_sunday?: OfferedSignup | null;
  next_offered_sunday?: OfferedSignup | null;
  last_successful_cooking_party_date?: string | null;
  auto_scheduling_eligible_from?: string | null;
  eligible_from?: string | null;
  welcome_batch?: WelcomeBatchState | null;
  strictness?: OptInStrictness;
}

export type WhatsAppBatchStatus =
  | 'awaiting_review' | 'warning' | 'paused' | 'completed';

export interface WhatsAppBatchMetrics {
  total: number; queued: number; sent: number; delivered: number;
  read: number; replies: number; stay: number; manual_only: number;
  program_opt_outs: number; stops: number; blocks_reports: number;
  invalid_numbers: number; negative_rate_percent?: number;
}

/** Staged welcome trial batch. First chunk sends on upload; the next
 * chunk never auto-sends — a supervisor continues after review, and
 * past a high-opt-out warning only with explicit confirmation. */
export interface WhatsAppSendBatch {
  id: string; program_id?: string; program_slug?: string;
  kind?: string; status: WhatsAppBatchStatus;
  batch_size: number; opt_out_threshold_percent: number;
  metrics: WhatsAppBatchMetrics;
  warning_active: boolean; warning_message?: string;
  last_continued_by_phone?: string | null; last_continued_at?: string | null;
  warning_acknowledged_by_phone?: string | null;
  warning_acknowledged_at?: string | null;
  created_at?: string; updated_at?: string;
  /** Only on the cleanup response. */
  cleanup_affected_family_ids?: string[];
  /** Families actually in this welcome group (cleanup scope). */
  items?: { family_id: string; family_name: string; status: string;
    outcome?: string; cleanup_marked?: boolean }[];
  /* Trial-batch gates (docs/api.md): observation window +
   * per-chunk warnings, snapshotted at batch creation. */
  chunks?: WhatsAppBatchChunk[];
  warning_reasons?: WhatsAppWarningReason[];
  observation_window_hours?: number;
  block_report_threshold_count?: number;
  opt_out_threshold_count?: number;
  invalid_threshold_count?: number;
  last_chunk_sent_at?: string | null;
  observation_unlock_at?: string | null;
  observation_locked?: boolean;
  continue_locked?: boolean;
  observation?: {
    window_hours?: number; enabled?: boolean;
    unlock_at?: string | null; locked?: boolean;
    override_by_phone?: string | null; override_at?: string | null;
    override_reason?: string;
  };
}

/** One per-chunk warning trigger that fired (judged per chunk;
 * cumulative totals never clear a bad chunk). */
export interface WhatsAppWarningReason {
  code?: string; chunk_number?: number; count?: number;
  threshold?: number; message?: string; detail?: string;
}

/** Per-chunk metrics + warning state inside a trial batch. */
export interface WhatsAppBatchChunk {
  chunk_number?: number;
  metrics?: Partial<WhatsAppBatchMetrics>;
  warning_active?: boolean;
  warning_reasons?: WhatsAppWarningReason[];
  sent_at?: string | null;
  [key: string]: unknown;
}

export type DuplicateReviewReason =
  | 'already_in_program' | 'other_family' | 'duplicate_in_file';
export type DuplicateReviewAction =
  | 'merge_into_existing' | 'create_separate' | 'discard';

/** Duplicate-phone upload row queued for supervisor merge review —
 * never silently skipped, merged, or duplicated. */
export interface DuplicatePhoneReview {
  id: string; program?: Id; program_slug?: string;
  phone: string; reason: DuplicateReviewReason;
  status: 'open' | 'resolved' | 'discarded';
  incoming_name?: string; incoming_family_name?: string;
  incoming_shelter?: Id | null;
  incoming_shelter_name?: string; opt_in_basis?: string;
  existing_family?: Id | null; existing_family_name?: string;
  existing_member?: Id | null; uploaded_by_phone?: string | null;
  resolution_action?: string; resolved_family?: Id | null;
  resolved_by_phone?: string | null; resolved_at?: string | null;
  resolution_note?: string; created_at?: string; updated_at?: string;
}

export type ClaimEventStatus =
  | 'claimed' | 'flagged' | 'link_revoked' | 'cleared';
export type ClaimEventAction = 'flag' | 'revoke_link' | 'clear';

/** Phone-only record claimed via OTP, for supervisor review. OTP is
 * the proof; normal claims need no action. No history contents. */
export interface ClaimEvent {
  id: string; phone: string; status: ClaimEventStatus;
  signup_name?: string; record_name?: string;
  name_mismatch: boolean; has_sensitive_history: boolean;
  needs_review: boolean;
  family_id?: string | null; family_name?: string;
  member_id?: string | null; user_id?: string | null; user_name?: string;
  programs?: { id: string; slug: string; name: string }[];
  review_note?: string; reviewed_at?: string | null;
  created_at?: string;
}

export interface ServiceRecord {
  id: Id; family?: PublicFamily; shelter?: Id; shift?: Id | null;
  service_date?: string; kind?: string;
  meals_served?: number; verified?: boolean; source?: string;
  created_at?: string;
  // Defensive extras for cross-program history payloads.
  shelter_name?: string; program_slug?: string; program_name?: string;
}

export interface VolunteerHistory {
  family: SupervisorFamily;
  upcoming_shifts: Offer[]; past_shifts: Offer[]; offers: Offer[];
  service_records: ServiceRecord[];
  counts: { upcoming: number; past: number; service_records: number; meals_served: number };
}

export interface HistoryCounts {
  upcoming: number; past: number; offers: number;
  service_records: number; meals_served: number; services_last_12m: number;
}
export interface ProgramHistory {
  program: { id: string; slug: string; name: string; brand_name?: string };
  membership_status?: string | null; joined_via?: string | null;
  upcoming_shifts: Offer[]; past_shifts: Offer[]; offers: Offer[];
  service_records: ServiceRecord[];
  award?: Award | null; counts: HistoryCounts;
}
/** GET /me/history/ — own history grouped per program, claimed
 * phone-only history included. No family -> empty programs/totals. */
export interface MyHistory {
  family_id: string | null; family_name?: string;
  programs: ProgramHistory[]; totals: HistoryCounts;
}

/** One row of the supervisor program roster. */
export interface RosterRow {
  shift_id: Id; date?: string; start_time?: string; status?: string;
  meals_needed?: number;
  shelter: { id: string; name: string };
  cook_family: PublicFamily | null; delivery_family: PublicFamily | null;
  delivery_run_status?: string | null;
}

export interface ImportRow {
  row: number; name: string; family_name?: string; phone: string;
  email?: string; shelter_preference?: string; shelter_id?: string | null;
  /** Preview: create | duplicate_review | error. Confirm: created |
   * queued_for_review | error. Duplicate phones queue for merge
   * review — they are never silently skipped or merged. */
  status: 'create' | 'duplicate_review' | 'error'
    | 'created' | 'queued_for_review';
  errors: string[]; family_id?: string | null;
  duplicate_reason?: DuplicateReviewReason;
  duplicate_review_id?: string; existing_family_id?: string | null;
  /** Per-row opt-in preview/result: attested when a basis covers the
   * row (its own column or the confirm-level attestation), else
   * unknown (no shift messages until a basis is recorded). */
  whatsapp_opt_in_basis?: string;
  whatsapp_opt_in_status?: WhatsAppOptInStatus;
}
export interface ImportPreview {
  summary: { total: number; create: number; duplicate_review: number; error: number };
  rows: ImportRow[];
  /** Standard attestation wording to pre-fill for existing-volunteer
   * uploads; the supervisor confirms/edits it and is the attester. */
  suggested_whatsapp_opt_in_basis?: string;
}
export interface ImportConfirm {
  summary: { total: number; created: number; queued: number; errors: number };
  created: ImportRow[]; queued: ImportRow[]; errors: ImportRow[];
  /** Staged welcome trial batch started by the upload (first chunk
   * sent, rest paused for review), or null when no welcome was due. */
  whatsapp_send_batch?: WhatsAppSendBatch | null;
}

export interface ProgramSupervisor {
  id: Id; program?: Id; user: Id; user_phone?: string; user_name?: string;
  is_active?: boolean; created_at?: string;
}
export interface CoordinatorAssignment {
  id: Id; user: Id; user_phone?: string; user_name?: string;
  shelter: Id; shelter_name?: string; role?: string; is_active?: boolean;
}
/** One row of GET /me/shelter-mappings/ — the caller's family shelter
 * join state across actively-joined programs. Left shelters are
 * included with joined/is_active false. */
export interface MyShelterMapping {
  id: Id; family_id: string;
  shelter_id: string; shelter_name: string; shelter_slug?: string;
  shelter_city?: string; shelter_area?: string;
  program_id: string; program_slug: string; program_name: string;
  joined: boolean; eligible: boolean;
  is_active: boolean; source?: string;
  created_at?: string; updated_at?: string;
}
export interface ShelterVolunteer {
  id: Id; shelter: Id; shelter_name?: string; family: Id;
  family_name?: string; primary_phone?: string;
  eligible: boolean; is_active: boolean;
  source?: string; notes?: string; fairness?: Fairness;
  mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
}
export interface ShelterMenuSelection {
  id: Id; shelter: Id; menu_item: Id; menu_item_detail?: Menu;
  is_active: boolean; serves_override?: number | null;
  effective_serves?: number; sort_order?: number; notes?: string;
}

/** Per-program WhatsApp/FB/IG settings. Secrets are write-only: the API
 * returns only *_configured and *_masked, never the value. */
export interface ChannelConfig {
  id?: Id; program?: Id; program_slug?: string;
  whatsapp_enabled?: boolean; whatsapp_phone_number_id?: string;
  whatsapp_business_account_id?: string; whatsapp_display_number?: string;
  whatsapp_api_version?: string; whatsapp_template_language?: string;
  whatsapp_otp_template?: string; whatsapp_offer_template?: string;
  whatsapp_signup_invite_template?: string;
  whatsapp_confirmed_template?: string;
  whatsapp_reminder_1month_template?: string;
  whatsapp_reminder_1week_template?: string;
  whatsapp_recognition_template?: string;
  whatsapp_family_invite_template?: string;
  whatsapp_intro_template?: string;
  /** Guardrails: attestation_allowed (default) lets supervisor-attested
   * opt-ins receive shift messages; confirmation_required tightens to
   * volunteer-confirmed only. Trial batch size default 10; warning
   * when program opt-outs/STOPs exceed the threshold % of sent
   * (default 25). */
  whatsapp_opt_in_strictness?: OptInStrictness;
  whatsapp_trial_batch_size?: number;
  whatsapp_trial_opt_out_threshold_percent?: number;
  /* Trial-batch gates (snapshotted onto new batches; edits never
   * apply retroactively). Observation default 24h, 0 disables.
   * Per-chunk warning counts: block/report 1, opt-out/STOP 2,
   * invalid 3; a count of 0 disables that trigger. */
  whatsapp_trial_observation_hours?: number;
  whatsapp_trial_block_report_threshold_count?: number;
  whatsapp_trial_opt_out_threshold_count?: number;
  whatsapp_trial_invalid_threshold_count?: number;
  [key: string]: unknown;
  facebook_enabled?: boolean; facebook_page_id?: string; facebook_handle?: string;
  instagram_enabled?: boolean; instagram_business_account_id?: string;
  instagram_handle?: string; posting_mode?: 'dry_run' | 'live';
  whatsapp_access_token_configured?: boolean; whatsapp_access_token_masked?: string;
  whatsapp_app_secret_configured?: boolean; whatsapp_app_secret_masked?: string;
  whatsapp_webhook_verify_token_configured?: boolean;
  whatsapp_webhook_verify_token_masked?: string;
  facebook_page_access_token_configured?: boolean;
  facebook_page_access_token_masked?: string;
  instagram_access_token_configured?: boolean;
  instagram_access_token_masked?: string;
  last_updated_by_phone?: string | null; updated_at?: string;
}

export interface ChannelTestResult {
  channel: 'whatsapp' | 'facebook' | 'instagram';
  program_slug?: string; posting_mode?: 'dry_run' | 'live';
  mode: 'dry_run' | 'live' | 'console' | 'disabled';
  status: string; detail: string;
  to?: string; log_id?: string; provider_message_id?: string;
  external_id?: string; error?: string;
}

/* --- One-tap Meta connect (supervisor) ---
 * Connecting stores the account/token only: it never enables the
 * channel or switches posting to live. Enabling stays a separate,
 * explicit step in Channel settings below. */

/** Channels that can be started through the Meta auth flow.
 * Instagram rides along with the Facebook Page flow (and can be
 * disconnected on its own). */
export type MetaConnectChannel = 'whatsapp' | 'facebook';

/** POST programs/<slug>/meta-connect/start/ response. When the
 * operator has not configured the Meta app the API returns
 * 503 {detail, code: 'meta_connect_not_configured'} instead. */
export interface MetaConnectStart {
  session_id: string; channel: MetaConnectChannel;
  authorization_url: string;
  sdk_config: {
    app_id: string; config_id: string;
    extras?: Record<string, unknown> | null;
  };
  redirect_uri: string; expires_at: string;
}

/** Token health from the status payload; null when never checked. */
export interface MetaConnectHealth {
  checked?: boolean | string | null; valid?: boolean | null;
  expires_at?: string | null; scopes?: string[];
}

/** GET programs/<slug>/meta-connect/status/ (also the disconnect
 * response). Ids/handles arrive masked; tokens never leave the API. */
export interface MetaConnectStatus {
  configured: { whatsapp: boolean; facebook: boolean };
  whatsapp: {
    connected: boolean; enabled: boolean;
    display_number?: string | null;
    phone_number_id_masked?: string | null;
    business_account_id_masked?: string | null;
    token_configured: boolean; health: MetaConnectHealth | null;
  };
  facebook: {
    connected: boolean; enabled: boolean;
    page_id_masked?: string | null; handle?: string | null;
    token_configured: boolean; health: MetaConnectHealth | null;
  };
  instagram: {
    connected: boolean; enabled: boolean;
    account_id_masked?: string | null; handle?: string | null;
    token_configured: boolean; health: MetaConnectHealth | null;
  };
}

export interface MetaWhatsAppPhoneNumber {
  id: string; display_number?: string | null;
  verified_name?: string | null; status?: string | null;
}

/** One WhatsApp Business account offered after auth. */
export interface MetaWhatsAppAccount {
  waba_id: string; name?: string | null;
  phone_numbers: MetaWhatsAppPhoneNumber[];
}

/** One Facebook Page offered after auth, with its linked Instagram
 * business account when the Page has one. */
export interface MetaPage {
  page_id: string; name?: string | null; handle?: string | null;
  instagram: { id: string; username?: string | null } | null;
}

export type MetaConnectSessionStatus =
  | 'pending_auth' | 'assets_pending' | 'completed' | 'failed' | 'expired';

/** GET programs/<slug>/meta-connect/sessions/<session_id>/ — after
 * the auth redirect the session is assets_pending and `assets`
 * lists what the supervisor can pick from. */
export interface MetaConnectSession {
  session_id: string; channel: MetaConnectChannel;
  status: MetaConnectSessionStatus;
  assets: {
    whatsapp_accounts: MetaWhatsAppAccount[];
    pages: MetaPage[];
  };
  error?: string | { detail?: string; code?: string } | null;
}

/** POST .../sessions/<session_id>/select/ body, per channel. */
export type MetaConnectSelectPayload =
  | { waba_id: string; phone_number_id: string }
  | { page_id: string; connect_instagram: boolean };

/** Select response: setup steps the backend ran (webhook subscribe,
 * phone registration) plus human-readable notes to show as-is. */
export interface MetaConnectSelectResult {
  status: 'completed';
  setup: {
    webhook_subscribed?: boolean; phone_registered?: boolean;
    notes: string[];
  };
  channel_config: ChannelConfig;
}

export interface Consent { id?: Id; kind: string; granted: boolean; }
export interface FamilyMember {
  id?: Id; name: string; relationship?: string; phone?: string;
  whatsapp_id?: string; is_minor?: boolean; is_minor_override?: boolean | null;
  /** Only after the user confirms combining two families into one. */
  confirm_merge?: boolean; merged?: boolean; already_member?: boolean;
  phone_stripped_for_minor?: boolean; detail?: string;
  is_primary?: boolean; phone_verified?: boolean; profile_complete?: boolean;
  profile_details_source?: string;
  consents?: Consent[];
  /** Adult member upload; always null for minors. */
  avatar_url?: string | null;
}
/** Privacy-safe family search result: name/adult first names
 * only. Never a phone, address, email, or a child's name. */
export interface FamilySearchResult {
  id: Id; name: string;
  adult_first_names: string[]; already_requested?: boolean;
}
export type FamilyJoinStatus =
  'pending' | 'approved' | 'declined' | 'withdrawn';
/** My request to join an existing family (requester's view). */
export interface FamilyJoinRequest {
  id: Id; status: FamilyJoinStatus;
  family: { id: Id; name: string };
  relationship?: string; message?: string;
  created_at?: string; decided_at?: string | null;
}
/** A request to join my family (adult member's view). No phone. */
export interface IncomingFamilyJoinRequest {
  id: Id; status: FamilyJoinStatus;
  requester_name: string; requester_family_name?: string;
  adults_joining: number; children_joining: number;
  relationship?: string; message?: string;
  created_at?: string; decided_at?: string | null;
  decided_via?: string; merged?: boolean; marked_minor?: boolean;
}
export interface VolunteerHoursEntry {
  id: Id; member: Id; member_name: string; date: string; hours: string;
  description: string; status: 'pending' | 'approved' | 'rejected';
  shift: Id | null;
}
export interface SignupAttendance {
  shift: Id; date: string; shelter: string;
  people: {
    entry: Id; name: string; hours: string; attended: boolean; can_change: boolean;
  }[];
}
export interface HoursPage<T> { results: T[]; next_offset: number | null }
export interface HoursReport {
  year: number; family_total: number; family_all_time: number;
  people: {
    member: Id; name: string; total: number; all_time: number;
    entries: { date: string; hours: number; description: string; source: string }[];
  }[];
}
export interface Family {
  id?: Id; name?: string; needs_family_name?: boolean;
  home_address?: string;
  /** Coarse home ZIP for closest-shelter matching. Own family only. */
  home_zip?: string;
  /** Payment handles: own family + organizers here; on a Signup,
   * team + organizers only. Never share/WhatsApp/public. */
  zelle_handle?: string; venmo_handle?: string;
  paypal_handle?: string; payment_display_name?: string;
  target_services_per_year?: number;
  mapped_shelter_ids?: Id[]; mapped_shelter_names?: string[];
  auto_scheduling?: AutoSchedulingInfo | null;
  program_slug?: string; shelter_slug?: string;
  primary_name?: string;
  members?: FamilyMember[];
}
export type SignupStage = 'unassigned' | 'confirmed' | 'waiting_for_pics'
  | 'ready_for_post' | 'completed' | 'cancelled';
/** Nearby shelters (within 10 miles) grouped onto ONE primary
 * Signup: lifecycle/menu/delivery/pics/post live on the
 * primary, linked shelters keep their own meals. Cook total_meals
 * in one go, one delivery pickup at the host
 * family's place (address gated by the API). Lists show the
 * primary only. */
export interface LinkedShift {
  shift_id: string; shelter_id: string; name: string;
  address?: string; notes?: string;
  city?: string; area?: string; meals_needed: number;
  is_primary?: boolean;
  basis?: string; distance_miles?: number | null;
}
/** Assign-time preview on shift detail: the nearby unassigned
 * shelters a cook+delivery assignment would group onto this
 * Signup when "also assign nearby shelters" is on. `shelters`
 * lists the grouped shelters (the primary may or may not be one
 * of them); `total_meals` is the grouped total and
 * `added_meals` what grouping adds over this shelter alone. */
export interface NearbyGroupShelter {
  shift_id: Id; shelter_id: Id; name: string;
  address?: string | null; notes?: string | null;
  city?: string | null; area?: string | null;
  meals_needed: number;
  distance_miles?: number | null;
  basis?: string | null;
}
export interface NearbyGroupPreview {
  shelters: NearbyGroupShelter[];
  shelter_count: number;
  total_meals: number;
  added_meals: number;
}
export interface ShiftGroup {
  id: string;
  primary_shift_id: string;
  basis?: 'distance' | 'city_area' | string;
  shelters: LinkedShift[];
  linked_shifts: LinkedShift[];
  total_meals: number;
  delivery_pickup?: {
    label: string; host_family?: string;
    address?: string | null;
  } | null;
}
export interface SupplyClaim {
  id: string; line_key: string; family_id: string;
  family_name: string; quantity: string;
  status: 'claimed' | 'brought' | 'released' | 'closed_host_provided'; created_at?: string | null;
}
export interface SupplyLine {
  key: string; menu_item: string;
  kind: 'ingredient' | 'supply' | 'packing';
  label: string; batches: number; total_meals: number; checked: boolean;
  claims?: SupplyClaim[];
}
export type MenuMode = 'unset' | 'in_app' | 'outside_app';
export interface HostPlan {
  cooking_location_type: 'home' | 'other';
  cooking_location_text?: string;
  pickup_time?: string | null; pickup_place?: string;
  pickup_note?: string;
  delivery_help_needed: boolean; delivery_open: boolean;
  contributors_open: boolean; contributor_cap?: number | null;
  contributor_count: number; contributors_full?: boolean;
  shelters?: { shift_id: string; name: string;
    meals_needed: number }[];
  total_meals?: number;
  handed_over: boolean; handed_over_at?: string | null;
  can_edit: boolean;
  payment_scope?: 'family_default' | 'signup_only' | null;
}
export interface PaymentHandles {
  host_family: string; display_name?: string;
  zelle?: string; venmo?: string; paypal?: string;
  scope?: 'family_default' | 'signup_only';
}
export interface ContributeCta {
  can_contribute_supplies: boolean; can_pay_for_supplies: boolean;
  message: string;
}
/** Server-computed Needs-attention flag (Kamal, Jan 1 2027). */
export interface SignupActionItem {
  kind: string; label: string; section: string;
  severity: 'urgent' | 'normal';
}
/** Substitute state, Ring 2/3 only; claimant name only for the
 * requesting family and organizers. */
export interface ReplacementSummary {
  id: Id; status: string; role: string;
  requested_by_family_id: string;
  requested_by_family_name: string;
  claimant_family_name?: string | null;
  asked_count: number; requested_at: string; is_mine: boolean;
}
export type RowStatusValue = 'ok' | 'attention' | 'blocking' | 'not_yet';
export interface SignupRowStatus { status: RowStatusValue; summary: string }
export type SignupRowArea = 'people' | 'shelters' | 'menu_supplies'
  | 'cooking' | 'delivery' | 'pics' | 'wrap_up';
export interface Shift {
  id: Id; shelter?: Shelter; shelter_name?: string; date?: string;
  start_time?: string; meals_needed?: number; status?: string; notes?: string;
  lifecycle_stage?: SignupStage; lifecycle_label?: string;
  host_attendees?: string; host_meal?: string;
  /** Ring 1: pending invite count only, never who. */
  pending_invite_count?: number;
  host_is_test_family?: boolean;
  is_test_family?: boolean;
  host_meals_count?: number | null; host_submitted_at?: string | null;
  posted_at?: string | null; photo_count?: number;
  /** Photos shared with consent; the count the waiting stage
   * gates on (#77). photo_count counts every upload. */
  consented_photo_count?: number;
  post_caption?: string | null;
  /** Not on the shift serializer today (editor payload carries
   * caption_edited_by/at); kept optional for older payloads. */
  thank_you_caption?: string | null;
  thank_you_caption_edited_by?: ThankYouEditedBy;
  thank_you_caption_edited_at?: string | null;
  menu_items?: Id[]; menu_items_detail?: Menu[]; menu_names?: string[];
  menu_text?: string;
  row_status?: Partial<Record<SignupRowArea, SignupRowStatus>>;
  contributors_open?: boolean; contributor_cap?: number | null;
  delivery_help_needed?: boolean; delivery_open?: boolean;
  menu_mode?: MenuMode;
  supply_list?: string[];
  supplies_checklist?: SupplyLine[];
  supply_claims?: SupplyClaim[];
  /** Team + organizers only; null for everyone else. */
  payment_handles?: PaymentHandles | null;
  host_plan?: HostPlan;
  contribute_cta?: ContributeCta | null;
  is_team_member?: boolean;
  assigned_family?: PublicFamily | null;
  cook_family?: PublicFamily | null;
  delivery_family?: PublicFamily | null;
  /** Null on the primary (and solo Signups); linked shifts point
   * at their primary and never appear as separate list cards. */
  primary_shift_id?: string | null;
  is_primary?: boolean; is_linked?: boolean;
  linked_shifts?: LinkedShift[];
  total_meals?: number;
  group_basis?: string;
  group?: ShiftGroup | null;
  /** What grouping nearby shelters would add if this Signup is
   * assigned cook+delivery with grouping on (shift detail). */
  nearby_group_preview?: NearbyGroupPreview | null;
  open_replacements?: number;
  /** Adult contributing people (host, delivery, contributors);
   * minors never included. Capped at 12; count is the true total. */
  contributors?: { name: string; avatar_url?: string | null;
    role?: string; family_id?: string; family_name?: string }[];
  contributor_count?: number;
  contributor_family_ids?: string[];
  /** Uploaded photo URLs (max 4); empty/absent = show no strip. */
  photo_thumbnails?: string[];
  /** Organizer-only on shift detail: waiting offers. */
  offers?: Offer[];
  invites?: InviteStatusRow[];
  /** Organizer-only invite-history timeline (shift detail). */
  invite_history?: InviteStatusRow[];
  cancel_reason?: string;
  cancelled_at?: string | null;
  cancel_reason_label?: string;
  completion_source?: 'host' | 'organizer' | 'app' | '';
  completion_at?: string | null;
  completion_label?: string | null;
  cancellation_source?: 'app' | 'organizer' | 'host' | '';
  cancellation_label?: string | null;
  thank_you_no_pics?: boolean;
  /** Server-decided history-row primary action for this viewer. */
  next_action?: 'complete_signup' | 'review_thank_you' | null;
  replacement?: ReplacementSummary | null;
  action_items?: SignupActionItem[];
  /** Organizer-only grace-week state for a past unfilled Signup. */
  past_unfilled?: {
    missing_roles: string[]; open_role_intent?: string;
    cancel_reason: string; auto_cancel_date: string | null;
    recorded_service: boolean; needs_organizer_flag: boolean;
    label: string;
  } | null;
  open_role_intent?: 'any' | 'host' | 'delivery' | null;
  delivery_details?: DeliveryDetails | null;
  addable_shelters?: AddableShelter[];
  viewer_cancelled_invite?: ViewerCancelledInvite | null;
}
export interface AddableShelter {
  shift_id: string; shelter_id: string;
  shelter_name: string; name: string;
  meals_needed: number; pending_invites?: number;
}
export interface ViewerCancelledInvite {
  offer_id: string; status: 'cancelled'; reason: string;
  shelter_name: string; message: string;
}
export interface DeliveryDetails {
  pickup: { label: string; host_family?: string | null;
    host_family_id?: string | null;
    address?: string | null;
    time?: string | null;
    host_contact?: { name: string; phone: string } | null };
  dropoffs: { shelter_id: string; name: string; address?: string;
    notes?: string;
    city?: string; area?: string; contact_name?: string;
    contact_phone?: string; meals_needed: number }[];
  total_meals: number;
}
/** GET shifts/<id>/host-submit/ prefill: attendees include accepted
 * contributor families; sources label where each value came
 * from so a guess is never presented as confirmed fact. */
export interface HostSubmitPrefill {
  shift_id: string; stage?: string; can_submit?: boolean;
  attendees: string; attendee_names?: string[];
  meal: string; meals_count: number | null;
  family_name?: string; needs_family_name?: boolean;
  menu_names?: string[];
  photo_count?: number; consented_photo_count?: number;
  missing?: string[];
  sources?: { attendees?: string; meal?: string; meals_count?: string };
  team_families?: {
    family_id: string; family_name: string; role: string;
    members: { id: string; name: string; is_minor?: boolean }[];
  }[];
  photos?: {
    id: string; url?: string | null;
    consent_confirmed: boolean; caption?: string;
  }[];
  completion_source?: string; completion_label?: string | null;
}
/** POST shifts/<id>/unlink/ — host/organizer removes one shelter
 * (linked, or the primary) from a grouped Signup; it needs a family
 * again. Removing the primary promotes the first linked Signup. */
export interface UnlinkShiftResult {
  unlinked_shift_id: string; unlinked_shelter_id: string;
  unlinked_shelter_name: string; primary_shift_id: string;
  was_primary?: boolean; promoted_shift_id?: string | null;
  promoted_shelter_name?: string | null;
  meals_removed: number; previous_total_meals: number;
  new_total_meals: number;
  remaining_linked_shift_ids: string[]; organizers_notified: number;
  auto_invites_started?: number;
  detail?: string; shift: Shift; unlinked_shift: Shift;
}
export interface LinkShiftResult {
  linked_shift_id: string; linked_shelter_name: string;
  primary_shift_id: string; previous_total_meals: number;
  new_total_meals: number; cancelled_invites: number;
  organizers_notified: number; detail?: string; shift: Shift;
}
/** One item of GET shifts/queue/ (ready first, then waiting). */
export interface ShiftQueueItem extends Shift {
  queue_stage: 'ready_for_post' | 'waiting_for_pics';
  checklist?: WaitingChecklistItem[]; missing?: string[];
  family_id?: string | null;
  family_name?: string | null; needs_family_name?: boolean;
  last_nudged_at?: string | null;
  caption?: string | null; auto_caption?: string | null;
  caption_is_edited?: boolean;
  caption_edited_by?: ThankYouEditedBy;
  caption_edited_at?: string | null; details_changed?: boolean;
  /** Photo objects on the current contract; bare URLs on older
   * payloads. The Ready editor fetches shifts/<id>/post/ itself. */
  photos?: (string | ThankYouPostPhoto)[];
  photo_urls?: string[];
}
export interface ShiftQueue {
  counts: { ready_for_post: number; waiting_for_pics: number; total: number };
  items: ShiftQueueItem[];
}
export interface Offer {
  id: Id; shift?: Shift; family?: PublicFamily; status?: string; role?: string;
  offered_at?: string; expires_at?: string | null;
  /** Grouped Signup this offer folds onto, when the API sends it
   * on the offer as well as on the shift. */
  primary_shift_id?: Id | null;
  alternates?: Shift[]; alternate_shifts?: Shift[];
}
export interface Replacement {
  id: Id; shift: Id; shift_date?: string; shelter?: Shelter;
  /** Grouped Signup card this folds onto (shift itself may be a
   * linked shelter, which never lists on its own). */
  primary_shift_id?: Id;
  meals_needed?: number; offer?: Id;
  requested_by_family?: PublicFamily; claimed_by_family?: PublicFamily | null;
  role?: string; status: string; note?: string; is_mine?: boolean;
  is_claimed_by_me?: boolean;
  /** Organizer for this shelter, even if not a volunteer. */
  can_coordinate_shelter?: boolean;
  /** Requesting family or that organizer: who may confirm/decline
   * a claim (mirrors the backend permission exactly). */
  can_confirm?: boolean;
  claimed_at?: string | null; confirmed_at?: string | null;
  fairness?: Fairness; claimed_by_fairness?: Fairness | null;
}

/** Staging/local-only WhatsApp simulation link kinds (backend
 * VolunteerActionToken.SimulationKind). Dead in production. */
export type SimulationKind =
  | 'offer' | 'reminder' | 'replacement' | 'welcome'
  | 'family_invite' | 'upload_pics' | 'otp';
export interface SimulationLink {
  id: Id; kind: SimulationKind; kind_label?: string;
  simulation: boolean; environment?: string;
  family_id?: string; family_name?: string;
  program_id?: string | null; program_slug?: string | null;
  shift_id?: string | null; offer_id?: string | null;
  replacement_id?: string | null;
  member_id?: string | null;
  expires_at?: string; revoked_at?: string | null;
  use_count?: number; last_action?: string; last_result?: string;
  last_action_at?: string | null; created_at?: string;
  /** Present only in the create response; shown once. */
  url?: string;
}
export interface SimulationLinkCreate {
  kind: SimulationKind; program_slug?: string;
  family_id?: Id; shift_id?: Id; offer_id?: Id;
  replacement_id?: Id; member_id?: Id;
  expires_in_hours?: number;
}
export interface Menu {
  id: Id; program?: Id | null; name?: string; description?: string; category?: string;
  allergens?: string; is_vegetarian?: boolean; serves?: number; recipe_notes?: string;
  ingredients?: string; supplies?: string; prep_steps?: string;
  prep_time_minutes?: number | null; is_active?: boolean;
}
export interface DeliveryRun {
  id: Id; shift?: Shift; family?: PublicFamily; status?: string; driver_name?: string;
  pickup_time?: string; delivered_at?: string; meals_delivered?: number; notes?: string;
}
export interface Photo {
  id: Id; shift?: Id | null; delivery_run?: Id | null;
  image?: string | null; image_url?: string; caption?: string;
  consent_confirmed?: boolean; created_at?: string;
  uploaded_by?: Id | null; can_delete?: boolean;
}
/** One pic on the per-Signup thank-you post editor
 * (GET/PATCH shifts/<id>/post/). selected + sort_order are the
 * organizer's post selection; a non-consented pic is locked and
 * can never be selected, shared or posted. */
export interface ThankYouPostPhoto {
  id: Id; url: string;
  consent_confirmed: boolean; can_delete: boolean;
  selected: boolean; sort_order: number | null;
}
export type ThankYouEditedBy = string | {
  id?: Id; name?: string; display_name?: string; family_name?: string;
} | null;
/** Normalized GET/PATCH shifts/<id>/post/ payload. caption is the
 * stored draft (auto_caption until edited); details_changed means
 * host details moved after the edit, so reset is offered instead of
 * silently overwriting. read_only once completed/cancelled. */
export interface ThankYouPost {
  shift?: Shift; shift_id: Id;
  caption: string; auto_caption: string;
  edited_by: ThankYouEditedBy; edited_at: string | null;
  details_changed: boolean; needs_family_name: boolean;
  family_name?: string | null; shelter_name?: string | null;
  date?: string | null; lifecycle_stage?: string;
  completed: boolean; read_only: boolean;
  photos: ThankYouPostPhoto[];
}
/** PATCH shifts/<id>/post/: store the edited caption and/or the
 * selected pics in post order, or reset the caption to auto. */
export interface ThankYouPostPatch {
  caption?: string; selected_photo_ids?: Id[];
  /** Canonical backend field (not `reset`). */
  reset_caption?: boolean; family_name?: string;
}
export interface Recognition {
  id?: Id; title?: string; body?: string; family?: Id | null;
  family_name?: string; shelter?: Id | null; shelter_name?: string;
  program_slug?: string;
  award_tier?: string; signup_url?: string; status?: string;
  rejection_reason?: string; approved_at?: string | null;
  published_at?: string | null;
}
export interface RecognitionPublishResult {
  post: Recognition;
  results: { channel: string; status: string; external_id?: string; error?: string }[];
}
export interface Award {
  rank?: number; family_id?: Id; family_name?: string; tier?: string;
  services_last_12m?: number; meals_served?: number; last_served?: string;
}
export interface OtpVerifyResponse {
  token: string; user: User; is_new_user: boolean;
  claimed_volunteer_record?: boolean; claim_conflict?: boolean;
  family_id?: string | null; joined_program_slug?: string | null;
}

// --- Role-first home summary (GET programs/{slug}/home-summary/)
export interface HomeShiftRef {
  shift_id: string; offer_id?: string | null; date: string;
  start_time?: string | null;
  shelter: { id: string; name: string; city?: string; area?: string };
  role?: string | null; meals_needed?: number; total_meals?: number;
  linked_shifts?: { shift_id: string; shelter_id: string; name: string; meals_needed: number }[];
  status?: string;
  menu?: string[];
  open_roles?: string[]; replacement_requested?: boolean; is_today?: boolean;
  replacement?: ReplacementSummary | null;
  action_items?: SignupActionItem[];
  needs_menu?: boolean; host_family_id?: string | null;
  host_family_name?: string | null;
  host_family_avatar_url?: string | null;
  host_is_test_family?: boolean;
  contributor_open?: boolean; contributor_count?: number;
  source?: string; expires_at?: string | null;
}
export interface HomeSignupPending {
  signups_needing_menu: number;
  signups_needing_photos: number;
  items: { title: string; date: string;
    host_family_id?: string | null;
    host_family_name?: string | null; shelter_id?: string | null;
    shelter_name?: string | null;
    shift_id: string;
    needs_menu: boolean; needs_photos: boolean }[];
}
export interface HomeVolunteer {
  family_id?: string; family_name: string; next_shift: HomeShiftRef | null;
  /** Auto-scheduling mode and mapped shelters for the family. */
  auto_scheduling?: AutoSchedulingInfo | null;
  pending_offers_count: number; pending_offers: HomeShiftRef[];
  history: { total_services: number; services_last_12m: number;
    meals_served: number; last_served?: string | null;
    award_tier?: string | null; pending_post_services?: number;
    last_signup_date?: string | null;
    last_signup_shift_id?: string | null };
  whatsapp_messages_enabled?: boolean;
  help_signups?: HomeShiftRef[]; joinable_signups?: HomeShiftRef[];
  waiting_for_pics_items?: { shift_id: string; date: string;
    shelter_name: string; shelter_id: string; photo_count: number;
    consented_photo_count?: number;
    total_meals?: number }[];
}
export interface AttentionCounts {
  ready_for_post: number;
  waiting_for_pics: number; recognition_drafts: number;
  approved_unpublished: number;
  unfilled_14d: number;
  duplicate_reviews_open: number; auto_scheduling_requests: number;
  needs_name: number; inactive: number; claim_conflicts_open: number;
  welcome_waiting?: number;
  total: number;
}
export interface HomeShelterQueue {
  queue: { mapped_volunteers: number; queued_volunteers: number };
  served: { families_served_last_12m: number; services_last_12m: number;
    meals_last_12m: number };
}
export interface HomeCoordinatorShelter extends HomeShelterQueue {
  shelter: { id: string; name: string; city?: string; area?: string };
  next_available_slot: HomeShiftRef | null;
  upcoming_shifts: number; upcoming_unfilled_count: number;
  signup_pending: HomeSignupPending;
  recognition_pending_count: number;
  recognition_pending: { id: string; title: string; shelter_name: string }[];
}
export interface HomeSupervisorShelter extends HomeShelterQueue {
  shelter: { id: string; name: string; city?: string; area?: string };
  coordinators: string[]; has_coordinator: boolean;
  next_service_date?: string | null;
  next_available_slot: HomeShiftRef | null;
  upcoming_shifts: number; upcoming_unfilled_count: number;
  filled_upcoming_count: number; meals_all_time: number;
  last_service_date?: string | null; attention: string[];
}
export interface WaitingChecklistItem {
  key: 'pics' | 'attendees' | 'meal' | 'meals' | 'family_name';
  label: string; done: boolean; detail: string;
}
export interface HomeLifecycleItem {
  shift_id: string; date: string; shelter_name: string;
  shelter_id: string; family_name?: string | null;
  family_id?: string | null;
  needs_family_name?: boolean; stage: string;
  checklist?: WaitingChecklistItem[]; missing?: string[];
  last_nudged_at?: string | null;
  host_attendees?: string; host_meal?: string;
  host_meals_count?: number | null;
  photo_count: number; consented_photo_count?: number;
  caption?: string | null; auto_caption?: string | null;
  caption_is_edited?: boolean;
  caption_edited_by?: ThankYouEditedBy;
  caption_edited_at?: string | null; details_changed?: boolean;
  photos: (string | ThankYouPostPhoto)[]; photo_urls?: string[];
  completion_source?: string; completion_label?: string | null;
  thank_you_no_pics?: boolean;
}
export interface NudgeResult {
  shift_id: string; missing: string[];
  checklist: { items: WaitingChecklistItem[]; missing: string[];
    ready: boolean; photo_count: number;
    consented_photo_count?: number };
  notification: { id: string; status: string; template: string;
    simulation: boolean; environment: string;
    blocked_reason?: string | null; created_at: string };
  detail: string;
}
export type SignupExceptionKind =
  | 'host_cancel' | 'no_show' | 'shelter_closure';
export interface SignupExceptionResult {
  kind: SignupExceptionKind; shift_id: string;
  family_name?: string | null; status?: string;
  lifecycle_stage?: string; families_notified?: number;
  shift?: Shift;
}
export interface ShelterClosureResult {
  shelter_id: string; shelter_name: string; is_active: boolean;
  cancelled_shift_ids: string[]; cancelled_count: number;
}
export interface HistoryImportRecord {
  id: Id; row_number: number; service_date?: string | null;
  shelter_name: string; family_name: string; status: string;
  message?: string;
}
export interface HistoryImportBatch {
  id: Id; filename?: string; status: string; total_rows: number;
  matched_rows: number; duplicate_rows: number; conflict_rows: number;
  imported_rows: number; created_at?: string;
  records?: HistoryImportRecord[];
}
export interface FamilyMergePreview {
  family_id: string; family_name: string; members: number;
  service_records: number; shift_offers: number;
  has_phone: boolean; has_login: boolean;
}
export interface FamilyMergeResult {
  mode: 'preview' | 'merged';
  surviving: FamilyMergePreview; absorbed: FamilyMergePreview;
  result?: { merged: boolean; members_moved: number;
    rows_moved: number; duplicate_rows_dropped: number };
  surviving_after?: FamilyMergePreview; detail?: string;
}
export interface OrphanCleanupResult {
  mode: 'dry-run' | 'run'; environment: string;
  counts: { orphan_families: number; members_removed: number;
    service_records_removed: number; families_removed: number };
  family_names: string[];
}
export interface HomeSummary {
  program: { slug: string; name: string; brand_name?: string };
  roles: string[]; date: string;
  display_role?: DisplayRole | null; display_role_label?: string | null;
  is_organizer?: boolean; can_manage_setup?: boolean;
  organizer_shelter_ids?: string[];
  volunteer: HomeVolunteer | null;
  attention?: AttentionCounts | null;
  coordinator: { shelters: HomeCoordinatorShelter[];
    totals: Record<string, number>;
    ready_for_post_items?: HomeLifecycleItem[];
    waiting_for_pics_items?: HomeLifecycleItem[] } | null;
  supervisor: {
    totals: { engaged_volunteers: number; engaged_definition: string;
      active_volunteers: number; meals_served_last_12m: number;
      meals_served_all_time: number; services_last_12m: number;
      services_all_time: number; families_served_last_12m: number;
      shelters: number; whatsapp_opt_in: Record<string, number> };
    shelters: HomeSupervisorShelter[];
    pending: Record<string, number>;
    ready_for_post_items?: HomeLifecycleItem[];
    waiting_for_pics_items?: HomeLifecycleItem[];
    channels: { whatsapp_enabled: boolean; whatsapp_display_number?: string;
      facebook_enabled: boolean; facebook_handle?: string;
      instagram_enabled: boolean; instagram_handle?: string;
      posting_mode: string };
    recent_service: { date: string; shelter_id?: string | null;
      shelter_name?: string | null; family_id?: string;
      family_name: string; kind: string; meals_served: number }[];
  } | null;
}

export interface AccessSettings {
  requires_organizer_invite?: boolean;
  organizers: { phone: string; name: string; user_id: string;
    is_self: boolean }[];
  blocked_numbers: { phone: string }[];
  beta_numbers: { phone: string }[];
  audit: { action: string; phone: string; actor_name: string;
    created_at: string }[];
}

export interface AppNotification {
  id: string; kind: string; title: string; body: string;
  actions: { action: string; label: string }[];
  deep_link: { route?: string; params?: Record<string, string> };
  program_slug?: string | null;
  read: boolean; actioned: boolean;
  action_taken?: string; action_channel?: string;
  created_at: string;
}
export interface AppNotificationsResponse {
  unread_count: number; notifications: AppNotification[];
}

/** Organizer invite dashboard (Phase 2). */
export interface InviteStatusRow {
  id: Id; family_id?: Id; family_name?: string;
  family_avatar_url?: string | null;
  kind?: 'invite' | 'auto_cancel';
  shift_id?: Id; date?: string; shelter_name?: string;
  status: 'pending' | 'accepted' | 'declined' | 'cancelled'
    | 'expired' | 'skipped' | 'withdrawn' | 'alternate'
    | 'auto_cancelled';
  raw_status?: string;
  role?: string; invited_role?: string;
  accepted_role?: string | null;
  source?: string; invited_by?: string | null;
  offered_at?: string; expires_at?: string | null;
  reminders_sent?: number; terminal_reason?: string | null;
  responded_at?: string | null;
  cancel_reason?: string; cancelled_at?: string;
}
export interface InviteSuggestion {
  family_id: Id; family_name: string;
  days_since_last_signup?: number | null;
  never_served?: boolean;
  services_last_12m?: number;
  last_served?: string | null;
  auto_scheduling_on?: boolean;
}
export interface ShiftInvitesPayload {
  shift_id: Id; date?: string; shelter_name?: string;
  invites: InviteStatusRow[];
  invite_history?: InviteStatusRow[];
  open_role_intent?: 'any' | 'host' | 'delivery' | null;
  auto_invite_role?: string | null;
  suggestions: InviteSuggestion[];
  /** Next 3 auto-eligible families auto-scheduling would invite
   * while host or delivery is open, stale-first. */
  next_auto_candidates?: InviteSuggestion[];
  pending_count: number; pending_target: number;
  over_pending_target: boolean;
  created?: Id[]; created_count?: number;
  skipped?: { family_id: Id; family_name?: string; reason: string }[];
  warning?: string;
  reminded_count?: number; reminder_skipped_count?: number;
}

/** Generic organizer invite link (Phase 4). */
export type InviteLinkRoleIntent =
  'any' | 'host' | 'contributor' | 'delivery';
export type InviteLinkStatus =
  'active' | 'expired' | 'revoked' | 'exhausted';
export interface InviteLinkRedemption {
  id: Id; family_id?: Id | null; family_name?: string | null;
  role?: string | null; outcome: string;
  joined_program?: boolean; created_at: string;
}
export interface InviteLink {
  id: Id; shift_id: Id;
  role_intent: InviteLinkRoleIntent; label?: string;
  status: InviteLinkStatus; expires_at: string;
  max_uses: number; uses: number; remaining_uses: number;
  revoked_at?: string | null; created_by?: string | null;
  created_at: string; redemptions: InviteLinkRedemption[];
  /** One-time only, in the create/rotate response. */
  token?: string; url?: string; deep_link?: string;
}
/** POST shifts/{id}/invite-links/share/ — create-or-reuse the one
 * shared link for a Signup (1-year expiry, unlimited uses). */
export interface SharedInviteLink {
  id: Id; url: string; deep_link?: string;
  expires_at: string; reused: boolean;
}
export interface InviteLinkLanding {
  date: string;
  shelters: { name: string; meals_needed: number }[];
  total_meals: number;
  open_roles: string[];
  host_family_name?: string | null;
  role_intent: InviteLinkRoleIntent;
  label?: string; status: InviteLinkStatus; expires_at: string;
}
export interface InviteLinkRedeemResult {
  detail: string; shift_id: Id; date: string; shelter_name: string;
  role?: string | null; offer_id?: Id | null;
  already_team: boolean; joined_program: boolean;
  link_status: InviteLinkStatus; uses: number; max_uses: number;
}

/** Organizer Health & usage dashboard (telemetry Phase A).
 * Aggregates only; mirrors dashboard_payload in
 * backend/apps/core/telemetry.py. Rates are 0..1 or null. */
export interface HealthUsageFunnelRow {
  sent: number; accepted: number; declined: number;
  skipped: number; expired: number;
  accept_rate: number | null;
  median_time_to_accept_hours: number | null;
}
export interface HealthUsage {
  range_days: number;
  shelter_id: string | null;
  cards: {
    crash_free_pct: number | null;
    js_error_count: number;
    app_open_count: number;
    api_p50_ms: number | null;
    api_p95_ms: number | null;
    api_5xx_rate: number | null;
    api_request_count: number;
    invite_accept_rate: number | null;
    median_time_to_accept_hours: number | null;
    signup_fill_rate: number | null;
    host_fill_rate: number | null;
    delivery_fill_rate: number | null;
  };
  invite_funnel_by_source: Record<string, HealthUsageFunnelRow>;
  signup_fill_by_shelter: {
    shelter_id: string; shelter_name: string; signups: number;
    host_filled: number; delivery_filled: number;
    contributors: number;
    host_fill_rate: number | null;
    delivery_fill_rate: number | null;
  }[];
  signup_count: number;
  alternate_date: {
    offers_alternate_taken: number; telemetry_picked: number;
  };
  generic_link: {
    redemption_attempts: number; accepted: number;
    redemption_rate: number | null;
  };
  health: {
    healthz: string;
    cron_jobs: Record<string, string>;
    whatsapp_by_template: Record<string, {
      sent: number; failed: number; blocked: number;
      queued: number; dev: number;
    }>;
    otp: {
      requested: number; verified: number;
      success_rate: number | null;
    };
  };
  adoption: {
    active_families_per_week: {
      week_start: string; active_families: number;
    }[];
    build_ota_distribution: {
      app_version: string; build_number: string;
      ota_update_id: string; count: number; families: number;
    }[];
    stale_version_families: number;
  };
  top_js_errors: {
    error_type: string; screen: string; build_number: string;
    ota_update_id: string; count: number;
    first_seen: string; last_seen: string;
  }[];
  retention_days: number;
}

// --- Sewa Feed (GET programs/{slug}/feed/ …)
export interface FeedActor {
  family_id?: string | null; family_name: string;
  avatar_url?: string | null;
}
export interface FeedPerson {
  name?: string | null;
  family_id?: string | null;
  family_name?: string | null;
  avatar_url?: string | null;
}
export interface FeedComment {
  id: Id;
  body: string;
  created_at: string;
  author: FeedPerson & { is_organizer?: boolean };
  can_delete: boolean;
}
export interface FeedEvent {
  id: Id;
  kind: string;
  headline: string;
  detail?: string | null;
  created_at: string;
  last_activity_at?: string | null;
  actor: FeedActor;
  signup: {
    shift_id: Id;
    date: string;
    shelter_id?: string | null;
    shelter_name: string;
    linked_shelters?: { id: string; name: string }[];
    linked_shelter_names?: string[];
    total_meals?: number | null;
  } | null;
  photos: { id: Id; url: string }[];
  heart_count: number;
  hearted_by_me: boolean;
  hearts_preview: FeedPerson[];
  comment_count: number;
  comments_preview: FeedComment[];
  can_heart: boolean;
  can_comment: boolean;
  can_hide: boolean;
  can_delete: boolean;
}
export interface FeedPage<T> {
  results: T[];
  next_cursor: string | null;
}

/* --- Family + Shelter detail landings (Dec 28 2026) ---
 * Server-gated payloads: keys the viewer may not see are absent,
 * never nulled-and-hidden in the UI. */
export interface ShelterRef {
  id: string; name: string; city?: string; area?: string;
  meals_needed?: number; is_active?: boolean;
}
export interface FamilyRef {
  id: string; name: string; avatar_url?: string | null;
}
export interface DetailSignupRow {
  offer_id?: string; shift_id: string; date: string;
  start_time?: string | null; shelter?: ShelterRef | null;
  role?: string; role_label?: string; status?: string;
  meals_needed?: number; lifecycle_stage?: string;
  lifecycle_label?: string;
  host_family?: FamilyRef | null;
  delivery_family?: FamilyRef | null;
  contributor_count?: number; needs?: string[];
  source?: string; reminders_sent?: number;
  expires_at?: string | null; offered_at?: string | null;
  cancel_reason?: string; cancel_reason_label?: string;
  /** History-row action fields (Dec 31 2026): server-decided
   * primary action + attribution labels (absent/null on another
   * family's public history). */
  completion_label?: string | null;
  cancellation_label?: string | null;
  thank_you_no_pics?: boolean;
  consented_photo_count?: number;
  next_action?: 'complete_signup' | 'review_thank_you' | null;
  replacement?: ReplacementSummary | null;
  action_items?: SignupActionItem[];
}
export interface DetailPhoto {
  id: string; url: string; caption?: string;
  shift_id?: string | null; date?: string | null;
}
export interface FamilyDetailMember {
  id?: string; name: string; relationship?: string; phone?: string;
  phone_verified?: boolean; is_primary?: boolean; is_minor?: boolean;
  is_minor_override?: boolean | null; has_login?: boolean;
  avatar_url?: string | null;
}
export interface FamilyDetail {
  family_id: string; name: string; avatar_url?: string | null;
  viewer: 'self' | 'organizer' | 'volunteer';
  program?: { id: string; slug: string; name: string;
    brand_name?: string } | null;
  membership_status?: string | null; is_active?: boolean;
  /** Self/organizer payloads only; false for browsing volunteers. */
  is_test_family?: boolean;
  since?: string | null;
  stats: { signups: number; upcoming: number;
    meals_credited: number; services: number };
  members: FamilyDetailMember[];
  shelters: { id: string; shelter: ShelterRef; joined: boolean;
    eligible: boolean; source?: string }[];
  history: {
    upcoming: DetailSignupRow[]; past: DetailSignupRow[];
    service_records: { id: string; date: string;
      shelter?: ShelterRef | null; shift_id?: string | null;
      meals_served: number; kind?: string }[];
    photos: DetailPhoto[];
    totals: { upcoming: number; past: number;
      meals_credited: number; services: number };
  };
  permissions: {
    can_edit_members: boolean; can_edit_details: boolean;
    can_edit_shelters: boolean; can_edit_auto: boolean;
    can_edit_invites: boolean; can_merge_remove_delete: boolean;
    can_view_notifications_privacy: boolean;
    can_flip_test_flag?: boolean;
  };
  /** Self + organizer only; absent for other volunteers. */
  details?: {
    name: string; home_address: string; home_zip: string;
    zelle_handle: string; venmo_handle: string;
    paypal_handle: string; payment_display_name: string;
  };
  auto_scheduling?: (AutoSchedulingInfo & {
    pending_invites?: number }) | null;
  invites?: {
    signups: DetailSignupRow[];
    family_invites: { id: string; invited_name: string;
      expires_at: string; expired: boolean }[];
    pending_count: number;
    /** Organizer / own-family invite-history timeline. */
    history?: InviteStatusRow[];
  };
  /** Own family only; absent for organizers and everyone else. */
  notifications_privacy?: {
    member_id?: string | null;
    consents: Record<string, boolean>;
    whatsapp_enabled?: boolean | null;
    push_enabled: boolean;
  };
}
export interface ShelterDetail {
  shelter_id: string; name: string; city?: string; area?: string;
  meals_needed?: number; is_active?: boolean;
  status_label: string;
  program: { id: string; slug: string; name: string;
    brand_name?: string };
  next_service?: DetailSignupRow | null;
  address: string; notes: string;
  address_missing?: boolean; coordinates_missing?: boolean;
  upcoming: DetailSignupRow[]; past: DetailSignupRow[];
  photos: DetailPhoto[];
  rotation: (FamilyRef & { mapping_id: string; eligible: boolean;
    is_own_family?: boolean; primary_phone?: string })[];
  menus: { id: string; menu_item_id: string; name: string;
    category?: string; description?: string; serves?: number;
    notes?: string }[];
  joined: boolean;
  viewer: 'organizer' | 'team' | 'volunteer';
  permissions: {
    can_edit: boolean; can_manage_signups: boolean;
    can_manage_rotation: boolean; can_manage_menus: boolean;
    can_close_reopen: boolean; can_join_leave: boolean;
  };
  /** Organizers of this shelter only. */
  issues?: { key: string; label: string; section: string;
    shift_id?: string }[];
  /** Signup team for this shelter + its organizers only. */
  contact?: { name: string; phone: string };
}

/** Bulk Manage-volunteers results: per-family, skips carry reasons. */
export interface BulkSkip {
  family_id: string; family_name: string;
  reason: string; reason_label: string;
}
export interface BulkInvitationsResult {
  turned_on: { family_id: string; family_name: string;
    offer_created?: boolean }[];
  skipped: BulkSkip[];
  turned_on_count: number; skipped_count: number;
}
export interface BulkRemoveResult {
  removed: { family_id: string; family_name: string }[];
  skipped: BulkSkip[];
  removed_count: number; skipped_count: number;
  invites_cancelled: number;
}

export interface PrivacyPreview {
  promise: string;
  choices: { hide_phone: boolean; no_tagging: boolean;
    hide_profile_picture: boolean };
  rings: {
    volunteers: { label: string; adult_names: string[];
      profile_picture_visible: boolean; phone: null;
      pickup_address: null; payment_handles: null;
      attendees: null; children: null };
    team_and_family: { label: string; family_name: string;
      adult_names: string[]; phone: string | null;
      phone_hidden_by_choice: boolean;
      pickup_address: string | null;
      payment_handles_present: boolean; attendees: string;
      children_names: string };
    organizers: { label: string; family_name: string;
      adult_names: string[]; phone: string | null;
      pickup_address: string | null;
      payment_handles_present: boolean; invite_history: string;
      children_names: string };
  };
}

export interface ManualSignupBody {
  date: string;
  shelters: { id: string; meals_needed: number }[];
  host_family_id?: string;
  delivery_family_id?: string;
  contributor_family_ids?: string[];
  new_host_family?: { name: string; phone?: string };
  new_delivery_family?: { name: string; phone?: string };
  new_contributor_families?: { name: string; phone?: string }[];
  menu_text?: string; note?: string; notify?: boolean;
  photo_ids?: string[];
}
export interface ManualSignupResult {
  shift_id: Id; date: string; status: string;
  lifecycle_stage: string; derived_status: string;
  reused_existing: boolean; warnings: string[];
  credited_family_ids: string[]; total_meals: number;
  shelter_ids: string[];
}
