import React from 'react';
import {
  ActivityIndicator, Linking, Platform, Pressable, View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  NavigationContainer, createNavigationContainerRef,
  getPathFromState, type LinkingOptions, type ParamListBase,
} from '@react-navigation/native';
import {
  createNativeStackNavigator,
  type NativeStackNavigationProp,
} from '@react-navigation/native-stack';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { AppIcon } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { OtpVerifyScreen, PublicSignupScreen, SignInScreen } from '../screens/AuthScreens';
import { AddMembersScreen, FamilyRegistrationScreen } from '../screens/OnboardingScreens';
import {
  HomeScreen, MenuSuppliesScreen, ProfilePrivacyScreen, ShiftsScreen,
} from '../screens/MainScreens';
import { ChannelSettingsScreen, ProgramSettingsScreen } from '../screens/ProgramScreens';
import {
  JoinProgramScreen, ManageHubScreen, ProgramSelectScreen,
  SetupHubScreen, ShelterEditScreen, VolunteerDetailScreen,
  VolunteerImportScreen, VolunteersScreen,
} from '../screens/RoleScreens';
import {
  RecognitionQueueScreen, ShelterManageScreen, ShiftManageScreen,
} from '../screens/CoordinatorScreens';
import { SimulationLinksScreen } from '../screens/SimulationScreens';
import { InviteLandingScreen } from '../screens/InviteLinkScreens';
import {
  FamilyInviteLandingScreen, OnboardingWizardScreen,
} from '../screens/OnboardingWizardScreens';
import { HistoryImportScreen } from '../screens/OrganizerToolsScreens';
import {
  FamilyProfileScreen, MyHistoryScreen, MySheltersScreen,
  PhoneChangeScreen, PhotoUploadScreen,
} from '../screens/VolunteerScreens';
import {
  HoursAddScreen, HoursAttendanceScreen, HoursReviewScreen, VolunteerHoursScreen,
} from '../screens/VolunteerHoursScreen';
import {
  NotificationSettingsScreen, NotificationsScreen, openDeepLinkTarget, PushEducationModal,
} from '../screens/NotificationScreens';
import { api } from '../api/client';
import { HealthUsageScreen } from '../screens/HealthUsageScreen';
import { SewaFeedDetailScreen } from '../screens/SewaFeedScreens';
import { ShelterIssuesScreen } from '../screens/ShelterIssuesScreen';
import { ThankYouPostEditorScreen } from '../screens/ThankYouPostScreens';
import {
  FamilyDetailScreen, FamilySectionScreen,
  ShelterDetailScreen, ShelterSectionScreen,
} from '../screens/FamilyShelterDetailScreens';
import {
  SignupContributionsScreen, SignupCookingScreen,
  SignupDeliveryScreen, SignupDetailScreen, SignupPeopleScreen,
  SignupSheltersScreen,
} from '../screens/SignupDetailScreens';
import { CompleteSignupScreen } from '../screens/CompleteSignupScreen';
import { ManualSignupScreen } from '../screens/ManualSignupScreen';
import {
  addPushTapListener, completePushEducation, getInitialPushTap,
  preparePushOnByDefault, type PushTapTarget,
} from '../utils/push';
import { flushTelemetry, trackScreenView } from '../utils/telemetry';
import { colors, fonts } from '../theme';
import { signupFromWebUrl } from '../utils/signupLink';
import {
  familyInviteTokenFromWebUrl, inviteTokenFromWebUrl,
  parseFamilyInviteToken, parseInviteToken,
} from '../utils/inviteLink';
import {
  parseSignupDetailLink, signupDetailFromWebUrl,
} from '../utils/signupDetailLink';
import type {
  FamilySection, ShelterSection, SignupSection,
} from './types';
import {
  familyDetailFromWebUrl, parseFamilyDetailLink,
  parseShelterDetailLink, shelterDetailFromWebUrl,
} from '../utils/detailLink';
import {
  replaceWebUrl, stripSensitiveParams, stripSensitiveWebUrl,
} from '../utils/safeUrl';
import type {
  AuthStackParamList, MainStackParamList, OnboardingStackParamList, TabParamList,
} from './types';

const AuthStack = createNativeStackNavigator<AuthStackParamList>();
const OnboardingStack = createNativeStackNavigator<OnboardingStackParamList>();
const MainStack = createNativeStackNavigator<MainStackParamList>();
const Tabs = createBottomTabNavigator<TabParamList>();

// No purple bar: ink title on warm paper, hairline under it. The
// page title lives once, in the header or the content, not both.
const headerOptions = {
  headerStyle: { backgroundColor: colors.paper },
  headerTintColor: colors.purple,
  // Large title lives in content; header is only the back affordance.
  headerTitle: '',
  headerTitleStyle: {
    fontFamily: fonts.bold, fontSize: 17, color: colors.text,
  },
  headerShadowVisible: false,
};

/**
 * Deep links for public signup posts. Signup links carry the program:
 *   annalakshmi://signup/sewa-annalakshmi/sophias-way
 * Legacy shelter-only links (annalakshmi://signup/sophias-way) land in
 * the same screen with one segment; it resolves to the default program.
 * The program + shelter are carried through sign-in into joining.
 * Phone-only volunteers never need these links or an account: they use
 * the secure WhatsApp action link for their Signup.
 */
const webOrigin = Platform.OS === 'web'
  ? (globalThis as { location?: { origin: string } }).location?.origin
  : undefined;
const linking: LinkingOptions<ParamListBase> = {
  prefixes: ['annalakshmi://', ...(webOrigin ? [webOrigin] : [])],
  config: {
    screens: {
      // Family invite first: invite/family/<token> must not be
      // read as a Signup invite with token "family".
      FamilyInviteLanding: 'invite/family/:token',
      InviteLanding: 'invite/:token',
      PublicSignup: 'signup/:programSlug?/:shelterSlug?',
      SignupDetail: 'signup-detail/:shiftId/:section?',
      // No thank-you-post path: that legacy action link resolves
      // via parseSignupDetailLink to detail + section=post, so
      // Back returns to the Signup detail, never out of it.
      // Detail landings. Family invite above wins first, so
      // invite/family/<token> never reads as family/<id>.
      FamilyDetail: 'family/:familyId/:section?',
      ShelterDetail: 'shelter/:shelterId/:section?',
      SignIn: 'signin', OtpVerify: 'verify',
    },
  },
  // Phone/code params stay in memory, never in the URL (#11):
  // React Navigation would otherwise serialize them as a query.
  getPathFromState: (state, options) =>
    stripSensitiveParams(getPathFromState(state, options)),
};

/**
 * Tabs follow the role(s) where the user serves: Manage is for
 * organizers. There is ONE Signups list — open,
 * mine, substitutes and delivery are filters/detail inside it,
 * not separate tabs or lists. Tab labels: Home / Signups /
 * Manage / Profile.
 */
function MainTabs() {
  const insets = useSafeAreaInsets();
  const { currentProgram, isSupervisor, isCoordinator, isOrganizer } = useAuth();
  // Any organizer sees Manage, even when the program flags them as
  // organizer without a supervisor/coordinator role row.
  const showManage = isOrganizer || isSupervisor || isCoordinator;
  return (
    <Tabs.Navigator screenOptions={({ route }) => ({
      ...headerOptions,
      tabBarActiveTintColor: colors.purple,
      // Muted purple passes AA on white; the default inactive gray did not.
      tabBarInactiveTintColor: colors.muted,
      // Safe-area aware: fixed height clipped labels at viewport bottom.
      tabBarStyle: {
        height: 60 + Math.max(insets.bottom, Platform.OS === 'web' ? 10 : 8),
        paddingBottom: Math.max(insets.bottom, Platform.OS === 'web' ? 10 : 8),
        paddingTop: 6, backgroundColor: colors.surface,
        borderTopWidth: 1, borderTopColor: colors.hairline,
      },
      tabBarLabelStyle: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 15 },
      tabBarIcon: ({ color, size }) => {
        const icons = {
          Home: 'home', Shifts: 'calendar',
          Manage: 'grid', Profile: 'person-circle',
        } as const;
        return (
          <View style={{ alignItems: 'center' }}>
            <AppIcon name={icons[route.name]} size={size} color={color} />
            {color === colors.purple ? (
              <View style={{ width: 5, height: 5, borderRadius: 3,
                backgroundColor: colors.goldBright, marginTop: 2 }} />
            ) : <View style={{ width: 5, height: 5, marginTop: 2 }} />}
          </View>
        );
      },
    })}>
      <Tabs.Screen name="Home" component={HomeScreen} options={{
        tabBarLabel: 'Home', tabBarAccessibilityLabel: 'Home',
        title: currentProgram
          ? `${currentProgram.brand_name ?? currentProgram.name}`
          : 'Annalakshmi',
        // Title lives in content and scrolls away; a fixed tab
        // header was a blank band (Kamal, Dec 25).
        headerShown: false,
      }} />
      <Tabs.Screen name="Shifts" component={ShiftsScreen} options={{
        tabBarLabel: 'Signups', tabBarAccessibilityLabel: 'Signups', title: 'Signups',
        // Title lives in content; an empty tab header was a blank
        // band above it (Kamal, Dec 25).
        headerShown: false,
      }} />
      {showManage ? (
        <Tabs.Screen name="Manage" component={ManageHubScreen} options={{
          tabBarLabel: 'Manage', tabBarAccessibilityLabel: 'Manage', title: 'Manage',
          headerShown: false,
        }} />
      ) : null}
      <Tabs.Screen name="Profile" component={ProfilePrivacyScreen}
        options={{ tabBarLabel: 'Profile', tabBarAccessibilityLabel: 'Profile', title: 'Profile', headerShown: false }} />
    </Tabs.Navigator>
  );
}

// Signed-in invite links cannot use the auth-only linking
// config, so the token is captured (web URL / native deep link)
// into pendingInvite and routed here once the main app mounts.
const navigationRef = createNavigationContainerRef<ParamListBase>();

export function RootNavigator() {
  const {
    user, restoring, hasAnyRole, rolePrograms, programChosen,
    finishOnboarding, setPendingSignup, pendingSignup,
    pendingInvite, setPendingInvite,
    pendingFamilyInvite, setPendingFamilyInvite,
    onboarding, onboardingDeferred, onboardingWizardRequested,
    resumeOnboardingWizard,
  } = useAuth();
  const routedInviteToken = React.useRef<string | undefined>(
    undefined);
  const routedFamilyInviteToken = React.useRef<string | undefined>(
    undefined);
  const [pendingSignupDetail, setPendingSignupDetail] =
    React.useState<{ shiftId: string; section?: SignupSection }
      | undefined>();
  const [pendingFamilyDetail, setPendingFamilyDetail] =
    React.useState<{ familyId: string; section?: FamilySection }
      | undefined>();
  const [pendingShelterDetail, setPendingShelterDetail] =
    React.useState<{ shelterId: string; section?: ShelterSection }
      | undefined>();
  // A signed-in user opening a signup link keeps the pending join:
  // parse the web pathname once and surface it on Home to join or
  // clear, instead of dropping it because linking is auth-only.
  React.useEffect(() => {
    // Old links may carry ?phone=…; strip before anything reads
    // it, and again after linking settles (it rewrites the URL
    // from navigation state on mount).
    if (Platform.OS === 'web') stripSensitiveWebUrl();
    const fromUrl = signupFromWebUrl();
    if (fromUrl.programSlug
      && fromUrl.programSlug !== pendingSignup.programSlug) {
      setPendingSignup(fromUrl);
    }
    // Generic invite link (Phase 4): keep the token through
    // sign-in/onboarding until it is redeemed or dismissed.
    const inviteToken = inviteTokenFromWebUrl();
    if (inviteToken && inviteToken !== pendingInvite?.token) {
      setPendingInvite({ token: inviteToken });
    }
    const familyToken = familyInviteTokenFromWebUrl();
    if (familyToken && familyToken !== pendingFamilyInvite?.token) {
      setPendingFamilyInvite({ token: familyToken });
    }
    const detail = signupDetailFromWebUrl();
    if (detail) setPendingSignupDetail(detail);
    const familyDetail = familyDetailFromWebUrl();
    if (familyDetail) setPendingFamilyDetail(familyDetail);
    const shelterDetail = shelterDetailFromWebUrl();
    if (shelterDetail) setPendingShelterDetail(shelterDetail);
    // Once on mount only: the URL does not change under us.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // After verification the address bar must not stay on /verify
  // while the signed-in app renders (#11). Hooks stay above the
  // restoring return or hook order changes between renders.
  React.useEffect(() => {
    if (Platform.OS !== 'web' || !user) return;
    const path = (globalThis as { location?: { pathname: string } })
      .location?.pathname ?? '';
    if (/^\/(verify|signin|signup|signup-detail|thank-you-post|invite|family|shelter)(\/|$)/.test(path)) replaceWebUrl('/');
    else stripSensitiveWebUrl();
  }, [user]);
  // Linking rewrites the URL from state after mount; strip again
  // after every render so an old ?phone= link cannot reappear.
  React.useEffect(() => {
    if (Platform.OS === 'web' && !user) stripSensitiveWebUrl();
  });
  React.useEffect(() => {
    const capture = (url?: string | null) => {
      const detail = parseSignupDetailLink(url);
      if (detail) {
        setPendingSignupDetail(detail);
        return;
      }
      const familyTokenFirst = parseFamilyInviteToken(url);
      if (!familyTokenFirst) {
        const familyDetail = parseFamilyDetailLink(url);
        if (familyDetail) {
          setPendingFamilyDetail(familyDetail);
          return;
        }
        const shelterDetail = parseShelterDetailLink(url);
        if (shelterDetail) {
          setPendingShelterDetail(shelterDetail);
          return;
        }
      }
      const familyToken = parseFamilyInviteToken(url);
      if (familyToken) {
        setPendingFamilyInvite({ token: familyToken });
        return;
      }
      const token = parseInviteToken(url);
      if (token) setPendingInvite({ token });
    };
    void Linking.getInitialURL().then(capture).catch(() => {});
    const sub = Linking.addEventListener('url',
      (event) => capture(event.url));
    return () => sub.remove();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // A pending invite routes to its landing once the signed-in
  // main app is up (existing volunteer one-tap, or a new
  // volunteer right after onboarding finishes). During
  // onboarding it simply waits in pendingInvite.
  // A required confirmation (e.g. existing number logging into
  // its family) surfaces even when nothing else blocks.
  const showWizard = Boolean(user && onboarding
    && !onboardingDeferred
    && (onboarding.blocking || onboardingWizardRequested
      || onboarding.confirmation?.required
      || onboarding.next_step === 'confirm_context'));
  React.useEffect(() => {
    // While the wizard is up, a Signup invite is onboarding
    // context (confirm before joining), not a direct redeem.
    if (showWizard) return;
    if (!user || !hasAnyRole || !pendingInvite?.token) return;
    if (routedInviteToken.current === pendingInvite.token) return;
    if (!navigationRef.isReady()) return;
    routedInviteToken.current = pendingInvite.token;
    navigationRef.navigate('InviteLanding',
      { token: pendingInvite.token });
  }, [user, hasAnyRole, pendingInvite, showWizard]);
  React.useEffect(() => {
    if (!pendingInvite) routedInviteToken.current = undefined;
  }, [pendingInvite]);
  // A family invite opened while signed in goes through the
  // wizard confirmation, even for a complete account. Once per
  // token, so "Not now" is not overridden by this effect.
  React.useEffect(() => {
    if (!user || !onboarding || !pendingFamilyInvite?.token) return;
    if (routedFamilyInviteToken.current
      === pendingFamilyInvite.token) return;
    routedFamilyInviteToken.current = pendingFamilyInvite.token;
    if (!onboarding.blocking) resumeOnboardingWizard();
  }, [user, onboarding, pendingFamilyInvite,
    resumeOnboardingWizard]);
  React.useEffect(() => {
    if (!pendingFamilyInvite) {
      routedFamilyInviteToken.current = undefined;
    }
  }, [pendingFamilyInvite]);
  const pushDefaultForUser = React.useRef<string | undefined>(
    undefined);
  const [pushEducationUserId, setPushEducationUserId] =
    React.useState<string | undefined>();
  const [pushEducationBusy, setPushEducationBusy] =
    React.useState(false);
  const needsProgramSelection = Boolean(user) && hasAnyRole
    && rolePrograms.length > 1 && !programChosen;
  const pastOnboarding = Boolean(user && !showWizard
    && !needsProgramSelection && (hasAnyRole || onboarding));
  React.useEffect(() => {
    if (!user) {
      pushDefaultForUser.current = undefined;
      setPushEducationUserId(undefined);
      setPushEducationBusy(false);
      return;
    }
    // Flush pre-sign-in telemetry queue (app_open / OTP events).
    void flushTelemetry();
    // Push is ON by default, but never prompt during onboarding.
    // Once past it, register an already-granted device silently
    // or show the education screen; only Allow there can show
    // the OS prompt. Invite landings go first, then this runs
    // when their pending token clears. Once per user per launch:
    // preparePushOnByDefault respects opt-out, a previous
    // education/prompt answer, and a final OS denial.
    if (!pastOnboarding || pendingInvite?.token
      || pendingFamilyInvite?.token) return;
    const userKey = String(user.id);
    if (pushDefaultForUser.current === userKey) return;
    pushDefaultForUser.current = userKey;
    void preparePushOnByDefault(user.id).then((result) => {
      if (result === 'education') {
        setPushEducationUserId(userKey);
      }
    }).catch(() => {
      // Push setup never blocks entering the app; next launch
      // retries because no education choice was recorded.
      pushDefaultForUser.current = undefined;
    });
  }, [user, pastOnboarding, pendingInvite, pendingFamilyInvite]);
  const finishPushEducation = React.useCallback(
    async (allow: boolean) => {
      if (!pushEducationUserId || pushEducationBusy) return;
      setPushEducationBusy(true);
      try {
        await completePushEducation(pushEducationUserId, allow);
      } catch {
        // Even if recording/registration fails, do not trap the
        // person on this screen. Granted permission re-registers
        // silently next launch; otherwise Notifications can ask.
      } finally {
        setPushEducationBusy(false);
        setPushEducationUserId(undefined);
      }
    }, [pushEducationUserId, pushEducationBusy]);
  // Push tap deep link: a tapped push carries notification_id +
  // deep_link {route, params} from the backend. Route it through
  // the same target logic as an inbox tap. Taps that arrive
  // signed out / mid-onboarding wait in pendingPushTap until the
  // main app is up; cold-start and live listener dedupe by tapKey.
  const [pendingPushTap, setPendingPushTap] =
    React.useState<PushTapTarget | undefined>();
  const handledPushTapKey = React.useRef<string | undefined>(
    undefined);
  React.useEffect(() => {
    const capture = (target: PushTapTarget | null) => {
      if (target) setPendingPushTap(target);
    };
    void getInitialPushTap().then(capture).catch(() => {});
    return addPushTapListener(capture);
  }, []);
  React.useEffect(() => {
    if (!pendingPushTap || !user || !hasAnyRole || showWizard) {
      return;
    }
    if (handledPushTapKey.current === pendingPushTap.tapKey) {
      setPendingPushTap(undefined);
      return;
    }
    if (!navigationRef.isReady()) return;
    handledPushTapKey.current = pendingPushTap.tapKey;
    const target = pendingPushTap;
    setPendingPushTap(undefined);
    if (target.notificationId) {
      void api.markNotificationRead(target.notificationId)
        .catch(() => { /* read state is best-effort */ });
    }
    openDeepLinkTarget(
      navigationRef as unknown as
        NativeStackNavigationProp<MainStackParamList>,
      target.deepLink);
  }, [pendingPushTap, user, hasAnyRole, showWizard]);
  React.useEffect(() => {
    if (!pendingSignupDetail || !user || !hasAnyRole || showWizard) {
      return;
    }
    if (!navigationRef.isReady()) return;
    const target = pendingSignupDetail;
    setPendingSignupDetail(undefined);
    navigationRef.navigate('SignupDetail', target);
  }, [pendingSignupDetail, user, hasAnyRole, showWizard]);
  React.useEffect(() => {
    if (!pendingFamilyDetail || !user || !hasAnyRole || showWizard) {
      return;
    }
    if (!navigationRef.isReady()) return;
    const target = pendingFamilyDetail;
    setPendingFamilyDetail(undefined);
    navigationRef.navigate('FamilyDetail', target);
  }, [pendingFamilyDetail, user, hasAnyRole, showWizard]);
  React.useEffect(() => {
    if (!pendingShelterDetail || !user || !hasAnyRole || showWizard) {
      return;
    }
    if (!navigationRef.isReady()) return;
    const target = pendingShelterDetail;
    setPendingShelterDetail(undefined);
    navigationRef.navigate('ShelterDetail', target);
  }, [pendingShelterDetail, user, hasAnyRole, showWizard]);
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
  // Each stack's initial screen stays FIRST in its stack. The
  // conditional stacks share one NativeStackNavigator component,
  // so the router/state carry across the sign-in transition and
  // a later stack's initialRouteName is not re-read; when no
  // route survives the switch, React Navigation falls back to
  // the first route name. InviteLanding first therefore mounted
  // it with no token right after sign-in (PR136 e2e smoke).
  return (
    <>
    <NavigationContainer ref={navigationRef}
      linking={user ? undefined : linking}
      onReady={() => {
        trackScreenView(navigationRef.getCurrentRoute()?.name ?? '');
        void flushTelemetry();
      }}
      onStateChange={() => {
        trackScreenView(navigationRef.getCurrentRoute()?.name ?? '');
      }}>
      {!user ? (
        <AuthStack.Navigator screenOptions={headerOptions} initialRouteName="PublicSignup">
          <AuthStack.Screen name="PublicSignup" component={PublicSignupScreen} options={{ title: 'Annalakshmi', headerShown: false }} />
          <AuthStack.Screen name="FamilyInviteLanding" component={FamilyInviteLandingScreen} options={{ title: 'Join this family group', headerShown: false }} />
          <AuthStack.Screen name="InviteLanding" component={InviteLandingScreen} options={{ title: 'Join this Signup', headerShown: false }} />
          <AuthStack.Screen name="SignIn" component={SignInScreen} options={{ title: 'Continue', headerShown: false }} />
          <AuthStack.Screen name="OtpVerify" component={OtpVerifyScreen} options={{ title: 'WhatsApp code', headerShown: false }} />
        </AuthStack.Navigator>
      ) : showWizard ? (
        <OnboardingStack.Navigator screenOptions={headerOptions} initialRouteName="OnboardingWizard">
          <OnboardingStack.Screen name="OnboardingWizard" component={OnboardingWizardScreen} options={{ title: 'Welcome to Annalakshmi', headerShown: false }} />
          <OnboardingStack.Screen name="FamilyInviteLanding" component={FamilyInviteLandingScreen} options={{ title: 'Join this family group' }} />
          <OnboardingStack.Screen name="InviteLanding" component={InviteLandingScreen} options={{ title: 'Join this Signup' }} />
          <OnboardingStack.Screen name="JoinProgram" options={{ title: 'Join Annalakshmi' }}>
            {() => <JoinProgramScreen onFinish={finishOnboarding} />}
          </OnboardingStack.Screen>
          <OnboardingStack.Screen name="FamilyRegistration" options={{ title: 'Your family' }}>
            {({ navigation }) => (
              <FamilyRegistrationScreen navigation={navigation}
                onFinish={finishOnboarding} />)}
          </OnboardingStack.Screen>
          <OnboardingStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {() => <AddMembersScreen onDone={finishOnboarding} />}
          </OnboardingStack.Screen>
        </OnboardingStack.Navigator>
      ) : needsProgramSelection ? (
        <MainStack.Navigator screenOptions={headerOptions}>
          <MainStack.Screen name="ProgramSelect" component={ProgramSelectScreen}
            options={{ title: 'Choose where you serve' }} />
        </MainStack.Navigator>
      ) : !hasAnyRole && !onboarding ? (
        // Legacy join flow only when the backend has no onboarding
        // state yet. With state, skipped/pending/complete users
        // reach Home (alert + Profile resume), never a wall.
        <OnboardingStack.Navigator screenOptions={headerOptions} initialRouteName="JoinProgram">
          <OnboardingStack.Screen name="JoinProgram" options={{ title: 'Join Annalakshmi' }}>
            {() => <JoinProgramScreen onFinish={finishOnboarding} />}
          </OnboardingStack.Screen>
          <OnboardingStack.Screen name="InviteLanding" component={InviteLandingScreen} options={{ title: 'Join this Signup' }} />
          <OnboardingStack.Screen name="FamilyRegistration" options={{ title: 'Your family' }}>
            {({ navigation }) => (
              <FamilyRegistrationScreen navigation={navigation}
                onFinish={finishOnboarding} />)}
          </OnboardingStack.Screen>
          {/* No shelter-pick step: after family members, signup is
              done and Home prompts the family to join a shelter. */}
          <OnboardingStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {() => <AddMembersScreen onDone={finishOnboarding} />}
          </OnboardingStack.Screen>
        </OnboardingStack.Navigator>
      ) : (
        <MainStack.Navigator screenOptions={headerOptions} initialRouteName="Tabs">
          <MainStack.Screen name="Tabs" component={MainTabs} options={{ headerShown: false }} />
          <MainStack.Screen name="InviteLanding" component={InviteLandingScreen} options={{ title: 'Join this Signup' }} />
          <MainStack.Screen name="FamilyInviteLanding" component={FamilyInviteLandingScreen} options={{ title: 'Join this family group' }} />
          <MainStack.Screen name="ProgramSelect" component={ProgramSelectScreen} options={{ title: 'Switch where you serve' }} />
          <MainStack.Screen name="SignupDetail" component={SignupDetailScreen} options={{ title: 'Signup' }} />
          <MainStack.Screen name="SignupPeople" component={SignupPeopleScreen} options={{ title: 'People & roles' }} />
          <MainStack.Screen name="CompleteSignup" component={CompleteSignupScreen} options={{ title: 'Complete Signup' }} />
          <MainStack.Screen name="ManualSignup" component={ManualSignupScreen} options={{ title: 'Record a Signup' }} />
          <MainStack.Screen name="SignupDelivery" component={SignupDeliveryScreen} options={{ title: 'Delivery' }} />
          <MainStack.Screen name="SignupShelters" component={SignupSheltersScreen} options={{ title: 'Shelters' }} />
          <MainStack.Screen name="SignupCooking" component={SignupCookingScreen} options={{ title: 'Cooking' }} />
          <MainStack.Screen name="SignupContributions" component={SignupContributionsScreen} options={{ title: 'Contributions' }} />
          <MainStack.Screen name="FamilyDetail" component={FamilyDetailScreen} options={{ title: 'Family' }} />
          <MainStack.Screen name="FamilySection" component={FamilySectionScreen} options={{ title: 'Family' }} />
          <MainStack.Screen name="ShelterDetail" component={ShelterDetailScreen} options={{ title: 'Shelter' }} />
          <MainStack.Screen name="ShelterSection" component={ShelterSectionScreen} options={{ title: 'Shelter' }} />
          <MainStack.Screen name="Notifications" component={NotificationsScreen} options={{ title: 'Notifications' }} />
          <MainStack.Screen name="NotificationSettings" component={NotificationSettingsScreen} options={{ title: 'Notifications' }} />
          <MainStack.Screen name="MenuSupplies" component={MenuSuppliesScreen} options={{ title: 'Menu & supplies' }} />
          <MainStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {({ navigation }) => <AddMembersScreen onDone={() => navigation.goBack()} />}
          </MainStack.Screen>
          <MainStack.Screen name="FamilyProfile" component={FamilyProfileScreen}
            options={({ navigation, route }) => ({
              title: 'Family profile',
              // Explicit back (#158/#160): the native iOS header
              // arrow left testers stuck on the Profile section
              // shortcuts. Same chevron, but our own tap target
              // with a real hit area. Section shortcuts came from
              // Profile, so return there directly (also clears any
              // duplicate stack entry that would look stuck); the
              // full family profile keeps normal back behaviour.
              headerLeft: () => (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Back"
                  hitSlop={12}
                  onPress={() => {
                    if (route.params?.section) {
                      navigation.navigate('Tabs', { screen: 'Profile' });
                    } else if (navigation.canGoBack()) {
                      navigation.goBack();
                    } else {
                      navigation.navigate('Tabs', { screen: 'Profile' });
                    }
                  }}
                  style={{ paddingRight: 8, paddingVertical: 4 }}>
                  <AppIcon name="chevron-back" size={28}
                    color={colors.purple} />
                </Pressable>
              ),
            })} />
          <MainStack.Screen name="HoursAttendance" component={HoursAttendanceScreen} options={{ title: 'Attendance' }} />
          <MainStack.Screen name="HoursAdd" component={HoursAddScreen} options={{ title: 'Other service' }} />
          <MainStack.Screen name="HoursReview" component={HoursReviewScreen} options={{ title: 'Review hours' }} />
          <MainStack.Screen name="VolunteerHours" component={VolunteerHoursScreen} options={{ title: 'Volunteer hours' }} />
          <MainStack.Screen name="MyHistory" component={MyHistoryScreen} options={{ title: 'My service history' }} />
          <MainStack.Screen name="PhoneChange" component={PhoneChangeScreen} options={{ title: 'Change phone number' }} />
          <MainStack.Screen name="JoinProgram" component={JoinProgramScreen} options={{ title: 'Join Annalakshmi' }} />
          <MainStack.Screen name="MyShelters" component={MySheltersScreen} options={{ title: 'My shelters' }} />
          <MainStack.Screen name="PhotoUpload" component={PhotoUploadScreen} options={{ title: 'Upload photos' }} />
          <MainStack.Screen name="ShelterEdit" component={ShelterEditScreen} options={{ title: 'Shelter' }} />
          <MainStack.Screen name="Volunteers" component={VolunteersScreen} options={{ title: 'Volunteers' }} />
          <MainStack.Screen name="VolunteerDetail" component={VolunteerDetailScreen} options={{ title: 'Volunteer' }} />
          <MainStack.Screen name="VolunteerImport" component={VolunteerImportScreen} options={{ title: 'Upload volunteers' }} />
          <MainStack.Screen name="HistoryImport" component={HistoryImportScreen} options={{ title: 'Import past meals' }} />
          <MainStack.Screen name="ShelterManage" component={ShelterManageScreen} options={{ title: 'Manage shelter' }} />
          <MainStack.Screen name="ShiftManage" component={ShiftManageScreen} options={{ title: 'Invite / assign' }} />
          <MainStack.Screen name="ThankYouPostEditor" component={ThankYouPostEditorScreen} options={{ title: 'Edit thank-you post' }} />
          <MainStack.Screen name="RecognitionQueue" component={RecognitionQueueScreen} options={{ title: 'Thank-you posts' }} />
          <MainStack.Screen name="ProgramSettings" component={ProgramSettingsScreen} options={{ title: 'Program settings' }} />
          <MainStack.Screen name="ChannelSettings" component={ChannelSettingsScreen} options={{ title: 'WhatsApp / Facebook / Instagram' }} />
          <MainStack.Screen name="SetupHub" component={SetupHubScreen} options={{ title: 'Setup' }} />
          <MainStack.Screen name="SimulationLinks" component={SimulationLinksScreen} options={{ title: 'WhatsApp preview' }} />
          <MainStack.Screen name="HealthUsage" component={HealthUsageScreen} options={{ title: 'Health & usage' }} />
          <MainStack.Screen name="SewaFeedDetail" component={SewaFeedDetailScreen} options={{ title: 'Sewa Feed' }} />
          <MainStack.Screen name="ShelterIssues" component={ShelterIssuesScreen} options={{ title: 'Shelters' }} />
        </MainStack.Navigator>
      )}
    </NavigationContainer>
    <PushEducationModal
      visible={Boolean(pushEducationUserId)}
      busy={pushEducationBusy}
      onAllow={() => void finishPushEducation(true)}
      onNotNow={() => void finishPushEducation(false)} />
    </>
  );
}
