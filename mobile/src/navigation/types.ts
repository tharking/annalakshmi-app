import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import type { Id } from '../api/types';

export type SignupParams = {
  programSlug?: string; shelterId?: string; shelterSlug?: string;
};
export type AuthStackParamList = {
  PublicSignup: SignupParams | undefined;
  SignIn: SignupParams | undefined;
  /** devCode: demo OTP from the API, only ever set in __DEV__ builds
   * when the backend has DEBUG on (it withholds dev_code otherwise). */
  OtpVerify: { phone: string; devCode?: string } & SignupParams;
};
/** Join-program path for a signed-in user with no roles/memberships.
 * Supervisor/coordinator users never see this as a wall. */
export type OnboardingStackParamList = {
  JoinProgram: undefined;
  FamilyRegistration: undefined;
  AddMembers: undefined;
  ShelterPick: undefined;
};
/** Detail screens reachable from the tabs. */
export type MainStackParamList = {
  Tabs: undefined;
  ProgramSelect: undefined;
  ShiftOffer: undefined;
  Waitlist: undefined;
  CookingParties: undefined;
  PartyDetail: { partyId: Id };
  MenuPartyCard: { shiftId?: Id } | undefined;
  DeliveryRun: undefined;
  Recognition: undefined;
  AddMembers: undefined;
  FamilyProfile: undefined;
  MyHistory: undefined;
  PhoneChange: undefined;
  JoinProgram: undefined;
  // Volunteer
  OpenShifts: undefined;
  MyApplications: undefined;
  Replacements: undefined;
  MyShelters: undefined;
  PhotoUpload: { partyId?: Id; shiftId?: Id };
  // Supervisor / coordinator
  ShelterEdit: { shelterId?: Id } | undefined;
  Roster: undefined;
  Volunteers: undefined;
  VolunteerDetail: { familyId: Id };
  VolunteerImport: undefined;
  HistoryImport: undefined;
  FamilyCleanup: undefined;
  // WhatsApp guardrails (supervisor)
  WhatsAppTrialBatches: undefined;
  DuplicateReviews: undefined;
  ClaimEvents: undefined;
  Supervisors: undefined;
  Coordinators: { shelterId: Id; shelterName?: string };
  ShelterManage: { shelterId: Id; shelterName?: string };
  ShiftManage: { shiftId: Id };
  RecognitionQueue: { shelterId?: Id; shelterName?: string } | undefined;
  ProgramSettings: undefined;
  ChannelSettings: undefined;
  ManageProgram: undefined;
  SetupHub: undefined;
  SimulationLinks: undefined;
};
export type TabParamList = {
  Home: undefined; Shifts: undefined; Parties: undefined;
  Manage: undefined; Profile: undefined;
};

export type AuthScreenProps<T extends keyof AuthStackParamList> = NativeStackScreenProps<AuthStackParamList, T>;
export type OnboardingScreenProps<T extends keyof OnboardingStackParamList> = NativeStackScreenProps<OnboardingStackParamList, T>;
export type MainScreenProps<T extends keyof MainStackParamList> = NativeStackScreenProps<MainStackParamList, T>;
