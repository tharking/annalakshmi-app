import React from 'react';
import { ActivityIndicator, View } from 'react-native';
import { NavigationContainer, type LinkingOptions } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { Ionicons } from '@expo/vector-icons';
import { roleSummary, useAuth } from '../context/AuthContext';
import { OtpVerifyScreen, PublicSignupScreen, SignInScreen } from '../screens/AuthScreens';
import { AddMembersScreen, FamilyRegistrationScreen, ShelterPickScreen } from '../screens/OnboardingScreens';
import {
  CookingPartiesScreen, DeliveryRunScreen, HomeScreen, MenuPartyCardScreen,
  ProfilePrivacyScreen, RecognitionScreen, ShiftOfferScreen, ShiftsScreen,
  WaitlistScreen,
} from '../screens/MainScreens';
import { ChannelSettingsScreen, ProgramSettingsScreen } from '../screens/ProgramScreens';
import {
  CoordinatorsScreen, JoinProgramScreen, ManageHubScreen, ProgramSelectScreen,
  RosterScreen, ShelterEditScreen, SupervisorsScreen, VolunteerDetailScreen,
  VolunteerImportScreen, VolunteersScreen,
} from '../screens/RoleScreens';
import {
  RecognitionQueueScreen, ShelterManageScreen, ShiftManageScreen,
} from '../screens/CoordinatorScreens';
import {
  ClaimEventsScreen, DuplicateReviewsScreen, WhatsAppTrialBatchesScreen,
} from '../screens/GuardrailScreens';
import {
  FamilyProfileScreen, MyApplicationsScreen, MyHistoryScreen, MySheltersScreen,
  OpenShiftsScreen, PartyDetailScreen, PhoneChangeScreen, PhotoUploadScreen,
  ReplacementsScreen,
} from '../screens/VolunteerScreens';
import { colors } from '../theme';
import type {
  AuthStackParamList, MainStackParamList, OnboardingStackParamList, TabParamList,
} from './types';

const AuthStack = createNativeStackNavigator<AuthStackParamList>();
const OnboardingStack = createNativeStackNavigator<OnboardingStackParamList>();
const MainStack = createNativeStackNavigator<MainStackParamList>();
const Tabs = createBottomTabNavigator<TabParamList>();

const headerOptions = {
  headerStyle: { backgroundColor: colors.purple },
  headerTintColor: '#fff',
  headerTitleStyle: { fontWeight: '700' as const },
};

/**
 * Deep links for public signup posts. Signup links carry the program:
 *   annalakshmi://signup/sewa-annalakshmi/sophias-way
 * Legacy shelter-only links (annalakshmi://signup/sophias-way) land in
 * the same screen with one segment; it resolves to the default program.
 * The program + shelter are carried through sign-in into joining.
 * Phone-only volunteers never need these links or an account: they use
 * the secure WhatsApp action link for their party.
 */
const linking: LinkingOptions<AuthStackParamList> = {
  prefixes: ['annalakshmi://'],
  config: {
    screens: {
      PublicSignup: 'signup/:programSlug?/:shelterSlug?',
      SignIn: 'signin', OtpVerify: 'verify',
    },
  },
};

/**
 * Tabs follow the role(s) in the selected program: Parties is a
 * volunteer capability, Manage is supervisor/coordinator. A
 * supervisor/coordinator who is not a volunteer does not see volunteer
 * tabs, and vice versa.
 */
function MainTabs() {
  const { currentProgram, isSupervisor, isCoordinator, isVolunteer } = useAuth();
  const showManage = isSupervisor || isCoordinator;
  return (
    <Tabs.Navigator screenOptions={({ route }) => ({
      ...headerOptions,
      tabBarActiveTintColor: colors.purple,
      tabBarIcon: ({ color, size }) => {
        const icons = {
          Home: 'home', Shifts: 'calendar', Parties: 'people',
          Manage: 'settings', Profile: 'person',
        } as const;
        return <Ionicons name={icons[route.name]} size={size} color={color} />;
      },
    })}>
      <Tabs.Screen name="Home" component={HomeScreen} options={{
        title: currentProgram
          ? `${currentProgram.brand_name ?? currentProgram.name}`
          : 'Annalakshmi',
      }} />
      <Tabs.Screen name="Shifts" component={ShiftsScreen} options={{
        title: `Shifts · ${roleSummary(currentProgram)}`,
      }} />
      {isVolunteer ? (
        <Tabs.Screen name="Parties" component={CookingPartiesScreen}
          options={{ title: 'Cooking parties' }} />
      ) : null}
      {showManage ? (
        <Tabs.Screen name="Manage" component={ManageHubScreen} options={{
          title: isSupervisor ? 'Manage program' : 'Manage shelter',
        }} />
      ) : null}
      <Tabs.Screen name="Profile" component={ProfilePrivacyScreen}
        options={{ title: 'Profile & privacy' }} />
    </Tabs.Navigator>
  );
}

export function RootNavigator() {
  const {
    user, restoring, hasAnyRole, rolePrograms, programChosen, finishOnboarding,
  } = useAuth();
  if (restoring) {
    return <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.cream }}>
      <ActivityIndicator color={colors.purple} size="large" />
    </View>;
  }
  // App states, program-first:
  //  signed out -> auth
  //  signed in, several programs, not chosen -> program selection first
  //  signed in, no roles/memberships -> join-program path
  //  otherwise -> role-driven main app (supervisor/coordinator with no
  //  family goes straight to their capabilities, no registration wall)
  const needsProgramSelection = Boolean(user) && hasAnyRole
    && rolePrograms.length > 1 && !programChosen;
  return (
    <NavigationContainer linking={user ? undefined : linking}>
      {!user ? (
        <AuthStack.Navigator screenOptions={headerOptions}>
          <AuthStack.Screen name="PublicSignup" component={PublicSignupScreen} options={{ title: 'Annalakshmi' }} />
          <AuthStack.Screen name="SignIn" component={SignInScreen} options={{ title: 'Sign in' }} />
          <AuthStack.Screen name="OtpVerify" component={OtpVerifyScreen} options={{ title: 'WhatsApp code' }} />
        </AuthStack.Navigator>
      ) : needsProgramSelection ? (
        <MainStack.Navigator screenOptions={headerOptions}>
          <MainStack.Screen name="ProgramSelect" component={ProgramSelectScreen}
            options={{ title: 'Choose a program' }} />
        </MainStack.Navigator>
      ) : !hasAnyRole ? (
        <OnboardingStack.Navigator screenOptions={headerOptions}>
          <OnboardingStack.Screen name="JoinProgram" options={{ title: 'Join a program' }}>
            {() => <JoinProgramScreen onFinish={finishOnboarding} />}
          </OnboardingStack.Screen>
          <OnboardingStack.Screen name="FamilyRegistration" component={FamilyRegistrationScreen}
            options={{ title: 'Your family' }} />
          <OnboardingStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {({ navigation }) => <AddMembersScreen onDone={() => navigation.navigate('ShelterPick')} />}
          </OnboardingStack.Screen>
          <OnboardingStack.Screen name="ShelterPick" options={{ title: 'Pick a shelter' }}>
            {() => <ShelterPickScreen onFinish={finishOnboarding} />}
          </OnboardingStack.Screen>
        </OnboardingStack.Navigator>
      ) : (
        <MainStack.Navigator screenOptions={headerOptions}>
          <MainStack.Screen name="Tabs" component={MainTabs} options={{ headerShown: false }} />
          <MainStack.Screen name="ProgramSelect" component={ProgramSelectScreen} options={{ title: 'Switch program' }} />
          <MainStack.Screen name="ShiftOffer" component={ShiftOfferScreen} options={{ title: 'Shift offers' }} />
          <MainStack.Screen name="Waitlist" component={WaitlistScreen} />
          <MainStack.Screen name="CookingParties" component={CookingPartiesScreen} options={{ title: 'Cooking parties' }} />
          <MainStack.Screen name="PartyDetail" component={PartyDetailScreen} options={{ title: 'Cooking party' }} />
          <MainStack.Screen name="MenuPartyCard" component={MenuPartyCardScreen} options={{ title: 'Menu / party card' }} />
          <MainStack.Screen name="DeliveryRun" component={DeliveryRunScreen} options={{ title: 'Delivery run' }} />
          <MainStack.Screen name="Recognition" component={RecognitionScreen} options={{ title: 'Recognition & awards' }} />
          <MainStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {({ navigation }) => <AddMembersScreen onDone={() => navigation.goBack()} />}
          </MainStack.Screen>
          <MainStack.Screen name="FamilyProfile" component={FamilyProfileScreen} options={{ title: 'Family profile' }} />
          <MainStack.Screen name="MyHistory" component={MyHistoryScreen} options={{ title: 'My service history' }} />
          <MainStack.Screen name="PhoneChange" component={PhoneChangeScreen} options={{ title: 'Change phone number' }} />
          <MainStack.Screen name="JoinProgram" component={JoinProgramScreen} options={{ title: 'Join a program' }} />
          <MainStack.Screen name="OpenShifts" component={OpenShiftsScreen} options={{ title: 'Open shifts' }} />
          <MainStack.Screen name="MyApplications" component={MyApplicationsScreen} options={{ title: 'My applications' }} />
          <MainStack.Screen name="Replacements" component={ReplacementsScreen} />
          <MainStack.Screen name="MyShelters" component={MySheltersScreen} options={{ title: 'My shelters' }} />
          <MainStack.Screen name="PhotoUpload" component={PhotoUploadScreen} options={{ title: 'Upload photos' }} />
          <MainStack.Screen name="ShelterEdit" component={ShelterEditScreen} options={{ title: 'Shelter' }} />
          <MainStack.Screen name="Roster" component={RosterScreen} options={{ title: 'Program roster' }} />
          <MainStack.Screen name="Volunteers" component={VolunteersScreen} />
          <MainStack.Screen name="VolunteerDetail" component={VolunteerDetailScreen} options={{ title: 'Volunteer' }} />
          <MainStack.Screen name="VolunteerImport" component={VolunteerImportScreen} options={{ title: 'Upload volunteers' }} />
          <MainStack.Screen name="WhatsAppTrialBatches" component={WhatsAppTrialBatchesScreen} options={{ title: 'Welcome trial batches' }} />
          <MainStack.Screen name="DuplicateReviews" component={DuplicateReviewsScreen} options={{ title: 'Duplicate-phone reviews' }} />
          <MainStack.Screen name="ClaimEvents" component={ClaimEventsScreen} options={{ title: 'Claimed records' }} />
          <MainStack.Screen name="Supervisors" component={SupervisorsScreen} options={{ title: 'Program Supervisors' }} />
          <MainStack.Screen name="Coordinators" component={CoordinatorsScreen} />
          <MainStack.Screen name="ShelterManage" component={ShelterManageScreen} options={{ title: 'Manage shelter' }} />
          <MainStack.Screen name="ShiftManage" component={ShiftManageScreen} options={{ title: 'Manage shift' }} />
          <MainStack.Screen name="RecognitionQueue" component={RecognitionQueueScreen} options={{ title: 'Recognition approval' }} />
          <MainStack.Screen name="ProgramSettings" component={ProgramSettingsScreen} options={{ title: 'Program settings' }} />
          <MainStack.Screen name="ChannelSettings" component={ChannelSettingsScreen} options={{ title: 'WhatsApp / Facebook / Instagram' }} />
          <MainStack.Screen name="ManageProgram" component={ManageHubScreen} options={{ title: 'Manage' }} />
        </MainStack.Navigator>
      )}
    </NavigationContainer>
  );
}
