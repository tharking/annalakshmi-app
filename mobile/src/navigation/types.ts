import type { NavigatorScreenParams } from '@react-navigation/native';
import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import type { SignupFilter, SignupRoleFilter } from '../screens/MainScreens';
import type { Id } from '../api/types';

/** Volunteers list Show filters. Cleanup queues are filters on
 * the one list (supervisor-only ones gated in the screen), the
 * same pattern as Signups alerts landing filtered. */
export type VolunteerFilter = 'needs_name' | 'inactive'
  | 'no_signup_or_invite' | 'auto_off'
  | 'auto_requested' | 'auto_on' | 'organizers'
  | 'same_phone' | 'matched_check' | 'possible_duplicates'
  | 'no_phone' | 'welcome_waiting' | 'welcome_stop'
  | 'marked_cleanup';
/** Exact Signup action a deep link lands on. The landing page
 * opens the matching subpage; back returns to the landing. */
export type SignupSection = 'overview' | 'people' | 'shelters'
  | 'menu' | 'supplies' | 'contributions' | 'invites' | 'cooking'
  | 'delivery' | 'photos' | 'post' | 'wrapup' | 'substitute';
export type FamilySection = 'overview' | 'members' | 'details'
  | 'shelters' | 'auto' | 'history' | 'invites' | 'notifications';
export type ShelterSection = 'overview' | 'address' | 'signups'
  | 'history' | 'rotation' | 'menus' | 'edit' | 'closure';
export type SignupParams = {
  programSlug?: string; shelterId?: string; shelterSlug?: string;
};
export type AuthStackParamList = {
  /** Generic invite link landing (Phase 4): public, no login. */
  InviteLanding: { token: string };
  /** Family-group invite landing: public, no login. */
  FamilyInviteLanding: { token: string };
  PublicSignup: SignupParams | undefined;
  SignIn: SignupParams | undefined;
  /** devCode: demo OTP from the API, only ever set in __DEV__ builds
   * when the backend has DEBUG on (it withholds dev_code otherwise). */
  OtpVerify: { phone: string; devCode?: string; isTestNumber?: boolean } & SignupParams;
};
/** Join-program path for a signed-in user with no roles/memberships.
 * Supervisor/coordinator users never see this as a wall. There is
 * no shelter-pick step in signup: families join shelters later
 * from Home, Profile or My shelters. */
export type OnboardingStackParamList = {
  /** Server-state onboarding wizard (name/confirm/program/family). */
  OnboardingWizard: undefined;
  InviteLanding: { token: string };
  FamilyInviteLanding: { token: string };
  JoinProgram: undefined;
  FamilyRegistration: undefined;
  AddMembers: undefined;
};
/** Detail screens reachable from the tabs. */
export type MainStackParamList = {
  Tabs: NavigatorScreenParams<TabParamList> | undefined;
  InviteLanding: { token: string };
  FamilyInviteLanding: { token: string };
  ProgramSelect: undefined;
  /** One Signup landing: summary + rows to its subpages. Every
   * View Signup link (Feed, alerts, push, shelter, history,
   * volunteer, Home) lands here for the exact Signup; a section
   * deep link opens that action subpage directly. */
  SignupDetail: { shiftId: Id; section?: SignupSection };
  SignupPeople: { shiftId: Id };
  SignupShelters: { shiftId: Id };
  SignupCooking: { shiftId: Id };
  CompleteSignup: { shiftId: Id };
  ManualSignup: undefined;
  /** One Family details landing: summary rows to subpages.
   * Every family bubble/name tap lands here; a section deep link
   * (family/<id>?section=history) opens that subpage on top. */
  FamilyDetail: { familyId: Id; section?: FamilySection;
    programSlug?: string };
  FamilySection: { familyId: Id; section: FamilySection;
    programSlug?: string };
  /** One Shelter details landing, same pattern
   * (shelter/<id>?section=signups|menus|rotation...). */
  ShelterDetail: { shelterId: Id; section?: ShelterSection;
    shelterName?: string };
  ShelterSection: { shelterId: Id; section: ShelterSection;
    shelterName?: string };
  SignupDelivery: { shiftId: Id };
  SignupContributions: { shiftId: Id };
  Notifications: undefined;
  NotificationSettings: undefined;
  MenuSupplies: { shiftId?: Id;
    section?: 'menu' | 'supplies' | 'contributions' } | undefined;
  AddMembers: undefined;
  FamilyProfile: { section?: 'privacy' | 'whatsapp' | 'family'
    | 'members' } | undefined;
  VolunteerHours: undefined;
  HoursAttendance: { year?: number } | undefined;
  HoursAdd: undefined;
  HoursReview: undefined;
  MyHistory: undefined;
  PhoneChange: undefined;
  JoinProgram: undefined;
  // Volunteer
  MyShelters: undefined;
  PhotoUpload: { shiftId?: Id;
    /** Add pics from the thank-you editor: back returns there. */
    returnToPost?: boolean };
  // Supervisor / coordinator
  ShelterEdit: { shelterId?: Id } | undefined;
  Volunteers: { filter?: VolunteerFilter } | undefined;
  VolunteerDetail: { familyId: Id };
  VolunteerImport: undefined;
  HistoryImport: undefined;
  // WhatsApp guardrails (supervisor)
  ShelterManage: { shelterId: Id; shelterName?: string;
    /** Deep link to the exact section the work lives in. */
    section?: 'Signups' | 'volunteers' | 'menus' | 'closure' };
  ShiftManage: { shiftId: Id };
  /** One thank-you post editor (Signup detail > Thank-you post,
   * section=post deep link); the queue Ready card embeds the
   * same editor inline. */
  ThankYouPostEditor: { shiftId: Id };
  RecognitionQueue: { shelterId?: Id; shelterName?: string;
    /** Deep link to the exact queue tab / Signup card. */
    tab?: 'ready' | 'waiting' | 'approve';
    shiftId?: Id } | undefined;
  ProgramSettings: undefined;
  ChannelSettings: undefined;
  SetupHub: undefined;
  SimulationLinks: undefined;
  /** Organizer Health & usage dashboard (telemetry Phase A). */
  HealthUsage: undefined;
  /** One Sewa Feed post: hearts, comments, composer. */
  SewaFeedDetail: { eventId: Id; programSlug?: string;
    focusComposer?: boolean };
  /** Shelters grouped by issue: needs attention / on track / closed. */
  ShelterIssues: undefined;
};
export type TabParamList = {
  Home: undefined;
  /** The one Signups list, preset by state/role/shelter filter. */
  Shifts: { filter?: SignupFilter; role?: SignupRoleFilter;
    shelterId?: string; resetAt?: number;
    /** Exact Signup landing: its month + exact need keys, or the
     * exact Signup card (Sewa Feed View Signup) expanded/highlighted. */
    date?: string; needs?: string; when?: string;
    /** Land on the first month with a match (Assign families). */
    firstMatch?: boolean;
    shiftId?: string;
    /** Source label for the highlighted card, e.g. 'Sewa Feed'. */
    from?: string } | undefined;
  Manage: undefined; Profile: undefined;
};

export type AuthScreenProps<T extends keyof AuthStackParamList> = NativeStackScreenProps<AuthStackParamList, T>;
export type OnboardingScreenProps<T extends keyof OnboardingStackParamList> = NativeStackScreenProps<OnboardingStackParamList, T>;
export type MainScreenProps<T extends keyof MainStackParamList> = NativeStackScreenProps<MainStackParamList, T>;

// CI trigger: verify agent-ready/cron/config/555 batch.
