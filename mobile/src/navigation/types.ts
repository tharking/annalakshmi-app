import type { NativeStackScreenProps } from '@react-navigation/native-stack';

export type AuthStackParamList = {
  PublicSignup: { shelterId?: string; shelterSlug?: string } | undefined;
  SignIn: { shelterId?: string; shelterSlug?: string } | undefined;
  OtpVerify: { phone: string; shelterId?: string; shelterSlug?: string };
};
export type OnboardingStackParamList = {
  FamilyRegistration: undefined;
  AddMembers: undefined;
  ShelterPick: undefined;
};
/** Detail screens reachable from the tabs. */
export type MainStackParamList = {
  Tabs: undefined;
  ShiftOffer: undefined;
  Waitlist: undefined;
  CookingParties: undefined;
  MenuPartyCard: undefined;
  DeliveryRun: undefined;
  Recognition: undefined;
  AddMembers: undefined;
  AddShelter: undefined;
};
export type TabParamList = { Home: undefined; Shifts: undefined; Parties: undefined; Profile: undefined };

export type AuthScreenProps<T extends keyof AuthStackParamList> = NativeStackScreenProps<AuthStackParamList, T>;
export type OnboardingScreenProps<T extends keyof OnboardingStackParamList> = NativeStackScreenProps<OnboardingStackParamList, T>;
export type MainScreenProps<T extends keyof MainStackParamList> = NativeStackScreenProps<MainStackParamList, T>;
