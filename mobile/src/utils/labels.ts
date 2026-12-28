/**
 * Plain-language glossary for Annalakshmi (UX audit §5).
 *
 * One term per concept, in the words volunteers use: Signup, serving,
 * cook together, ask, swap. Internal scheduling words (shift, slot,
 * offer, application, claim, replacement, queue, roster, channel,
 * opt-in, attestation, trial batch, program) must not reach the UI.
 * Exception: organizer-only "Program settings" (Kamal-approved).
 * API/model names keep their internal names; every user-visible enum
 * value goes through a label function here so terms cannot drift.
 */

/** Canonical user-facing terms. Use these instead of inventing synonyms. */
export const terms = {
  appName: 'Annalakshmi',
  orgName: 'Sewa Seattle',
  tagline: 'Together We Serve Better',
  headline: 'Cook together. Serve with love.',
  // The unit of service is a Signup, never a shift/slot/run.
  sunday: 'Signup',
  sundays: 'Signups',
  sundayService: 'Signup',
  yourNextService: 'Your next service',
  openSignups: 'Open Signups',
  sundaysWeAskedFor: 'Signups we asked for',
  aSignupForYourFamily: 'A Signup for your family',
  allSignups: 'All Signups',
  manageSignup: 'Manage Signup',
  findSubstitute: 'Find a substitute',
  swapSignup: 'Swap a Signup',
  weCanServe: 'We can serve this Signup',
  weCanCook: 'We can cook',
  weCanDeliver: 'We can deliver',
  weCanCookAndDeliver: 'We can cook and deliver',
  // Cooking together, never a cooking party.
  cookTogether: 'Cook together',
  hostFamily: 'Host family',
  guestFamily: 'Guest family',
  askToJoin: 'Ask to join',
  familiesWhoAskedToJoin: 'Families who asked to join',
  menuAndInviteCard: 'Menu and invite card',
  delivery: 'Delivery',
  deliveringTheFood: 'Delivering the food',
  // People and places.
  family: 'Family',
  shelter: 'Shelter',
  volunteer: 'Volunteer',
  organizer: 'Organizer',
  organizers: 'Organizers',
  leadOrganizer: 'Organizer',
  shelterLead: 'Organizer',
  manageShelter: 'Manage shelter',
  regulars: 'Regulars at this shelter',
  addToRegulars: 'Add to regulars',
  childUnder18: 'Child (under 18), kept private',
  // Thank-you posts, never recognition/awards queue.
  thankYouPosts: 'Thank-you posts',
  thankYouPostsToApprove: 'Thank-you posts to approve',
  thankYouLevel: 'Thank-you level',
  // Joining and settings: name Annalakshmi, never "the program".
  joinAnnalakshmi: 'Join Annalakshmi',
  annalakshmiSettings: 'Program settings',
  chooseWhereYouServe: 'Choose where you serve',
  switchWhereYouServe: 'Switch where you serve',
  // WhatsApp consent in plain words, never opt-in/attestation.
  agreedToWhatsApp: 'Agreed to WhatsApp messages',
  hasNotAgreedYet: "Hasn't agreed to WhatsApp messages yet",
  youConfirmTheyAgreed: 'You confirm they agreed',
  howDoYouKnow: 'How do you know? (saved with your name)',
  welcomeMessages: 'Welcome messages',
  // Data cleanup in plain words.
  samePhoneNumberTwice: 'Same phone number twice',
  matchedRecords: 'Matched records',
  signedInAndMatched: 'Signed in and matched to their old record',
  deleteCompletely: 'Delete completely',
  removeFromAnnalakshmi: 'Remove from Annalakshmi (history kept)',
  testMode: 'Test mode',
  nothingWaiting: 'Nothing waiting',
} as const;

export type Term = (typeof terms)[keyof typeof terms];

/** Humanize an unknown enum value: snake_case/kebab-case -> Capitalized words. */
export function humanLabel(value?: string | null): string {
  if (!value) return '';
  const words = value.trim().replace(/[_-]+/g, ' ').replace(/\s+/g, ' ');
  if (!words) return '';
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const STATUS_LABELS: Record<string, string> = {
  // Signups / service
  open: 'Needs a family',
  unassigned: 'Needs a family',
  waiting_for_pics: 'Needs pics / details',
  ready_for_post: 'Ready for post',
  assigned: 'Confirmed',
  confirmed: 'Confirmed',
  completed: 'Completed',
  cancelled: 'Cancelled',
  canceled: 'Cancelled',
  scheduled: 'Planned',
  en_route: 'On our way',
  delivered: 'Delivered',
  waiting: 'Waiting',
  // Asking / being asked
  pending: 'Waiting',
  offered: 'Asked, waiting for reply',
  accepted: 'Accepted',
  declined: 'Declined',
  approved: 'Approved',
  rejected: 'Not approved',
  // Thank-you posts
  draft: 'Draft',
  published: 'Published',
  queued: 'Waiting',
  queued_for_review: 'Waiting to be checked',
  awaiting_review: 'Waiting to be checked',
  // Membership / records
  active: 'Active',
  inactive: 'Inactive',
  claimed: 'Matched',
  already_in_program: 'Already in Annalakshmi',
  duplicate_review: terms.samePhoneNumberTwice,
  duplicate_in_file: 'Repeated in the file',
  flagged: 'Needs checking',
  resolved: 'Done',
  cleared: 'Done',
  clear: 'Done',
  create_separate: 'Keep as a separate family',
  merge_into_existing: 'Match to the family already listed',
  discard: 'Discard',
  discarded: 'Discarded',
  create: 'Add as new',
  // WhatsApp consent / messaging
  attested: 'Confirmed they agreed',
  opted_out: 'Asked not to get WhatsApp messages',
  unknown: 'Not known yet',
  manual_only: 'Only Signups they pick',
  auto: 'Automatic Signup offers',
  dry_run: terms.testMode,
  live: 'Live',
  paused: 'Paused',
  disabled: 'Turned off',
  enabled: 'Turned on',
  link_revoked: 'Link turned off',
  // Jobs on a Signup
  cook: 'Host',
  contributor: 'Contributor',
  delivery: 'Delivery',
  cook_delivery: 'Host and delivery',
  // Misc outcomes
  expired: 'Expired',
  failed: 'Did not go through',
  error: 'Something went wrong',
  warning: 'Needs attention',
  assets_pending: 'Photos still uploading',
  confirmation_required: 'Needs confirmation',
  pending_auth: 'Waiting to connect',
  none: 'No thank-you level yet',
};

/**
 * Human, capitalized label for a raw status/enum value.
 * Never render a raw enum (e.g. `cook_delivery`) in the UI.
 */
export function statusLabel(value?: string | null): string {
  if (!value) return '';
  return STATUS_LABELS[value] ?? humanLabel(value);
}

/**
 * Plain wording for how a family joined, for organizer lists,
 * volunteer detail and own history. Internal values (seed, import,
 * migration, unknown codes) are never shown: they return '' so the
 * line simply omits how they joined. `selfLabel` lets own-history
 * say "joined yourselves" where an organizer list says
 * "joined themselves".
 */
export function joinedViaLabel(
  value?: string | null, selfLabel = 'joined themselves',
  claimLabel = 'matched when they signed in',
): string {
  switch (value) {
    case 'signup_link': return 'joined from a signup link';
    case 'supervisor':
    case 'supervisor_csv': return 'added by an organizer';
    case 'self': return selfLabel;
    case 'app': return 'joined in the app';
    case 'claim': return claimLabel;
    default: return '';
  }
}

const ROLE_LABELS: Record<string, string> = {
  supervisor: terms.leadOrganizer,
  program_supervisor: terms.leadOrganizer,
  lead_organizer: terms.leadOrganizer,
  coordinator: terms.shelterLead,
  shelter_coordinator: terms.shelterLead,
  shelter_lead: terms.shelterLead,
  organizer: terms.organizer,
  volunteer: terms.volunteer,
  admin: terms.organizer,
  global_admin: terms.organizer,
  host: terms.hostFamily,
  guest: terms.guestFamily,
  cook: 'Host',
  contributor: 'Contributor',
  delivery: 'Delivery',
  cook_delivery: 'Host and delivery',
};

/** Human role name: supervisor/coordinator/admin all present as
 * Organizer (two levels only); volunteer stays Volunteer. */
export function roleLabel(value?: string | null): string {
  if (!value) return '';
  return ROLE_LABELS[value] ?? humanLabel(value);
}

/** Thank-you level (Platinum/Gold/Silver), never a raw tier enum. */
export function tierLabel(value?: string | null): string {
  if (!value || value === 'none') return 'No thank-you level yet';
  return humanLabel(value);
}

export interface RelationshipOption {
  value: string;
  label: string;
}

/**
 * Relationship picker options for adding a family member.
 * Values are the backend choices; labels are what people see.
 * ("Self" is the signed-in person, so it is not an add-member choice.)
 */
export const relationshipOptions: RelationshipOption[] = [
  { value: 'spouse', label: 'Spouse / partner' },
  { value: 'child', label: 'Child' },
  { value: 'parent', label: 'Parent' },
  { value: 'sibling', label: 'Sibling' },
  { value: 'other', label: 'Other' },
];

/** Every relationship value, including the signed-in person. */
export const allRelationshipOptions: RelationshipOption[] = [
  { value: 'self', label: 'Myself' },
  ...relationshipOptions,
];

export const RELATIONSHIP_OPTIONS = relationshipOptions;

export function relationshipLabel(value?: string | null): string {
  if (!value) return '';
  return allRelationshipOptions.find((o) => o.value === value)?.label
    ?? humanLabel(value);
}

/**
 * Real plurals, never "(s)". Returns the word only, for use after a
 * count the caller already prints:
 *   `${n} ${plural(n, 'Signup', 'Signups')}` -> "3 Signups"
 * The plural form defaults to singular + "s".
 */
export function plural(count: number, singular: string, pluralForm?: string): string {
  return count === 1 ? singular : (pluralForm ?? `${singular}s`);
}

/** Count plus word: countLabel(1, 'Signup') -> "1 Signup",
 * countLabel(2, 'family', 'families') -> "2 families". */
export function countLabel(count: number, singular: string, pluralForm?: string): string {
  return `${count} ${plural(count, singular, pluralForm)}`;
}
