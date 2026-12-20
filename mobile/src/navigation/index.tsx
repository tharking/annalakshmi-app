import React from 'react';
import { ActivityIndicator, View } from 'react-native';
import { NavigationContainer, type LinkingOptions } from '@react-navigation/native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { Ionicons } from '@expo/vector-icons';
import { useAuth } from '../context/AuthContext';
import { OtpVerifyScreen, PublicSignupScreen, SignInScreen } from '../screens/AuthScreens';
import { AddMembersScreen, FamilyRegistrationScreen, ShelterPickScreen } from '../screens/OnboardingScreens';
import {
  AddShelterScreen, CookingPartiesScreen, DeliveryRunScreen, HomeScreen,
  MenuPartyCardScreen, ProfilePrivacyScreen, RecognitionScreen, ShiftOfferScreen,
  ShiftsScreen, WaitlistScreen,
} from '../screens/MainScreens';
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
 * Deep links for public signup posts, e.g.
 *   annalakshmi://signup/sophias-way
 * The shelter slug is carried through sign-in into onboarding.
 */
const linking: LinkingOptions<AuthStackParamList> = {
  prefixes: ['annalakshmi://'],
  config: { screens: { PublicSignup: 'signup/:shelterSlug?', SignIn: 'signin', OtpVerify: 'verify' } },
};

function MainTabs() {
  return (
    <Tabs.Navigator screenOptions={({ route }) => ({
      ...headerOptions,
      tabBarActiveTintColor: colors.purple,
      tabBarIcon: ({ color, size }) => {
        const icons = { Home: 'home', Shifts: 'calendar', Parties: 'people', Profile: 'person' } as const;
        return <Ionicons name={icons[route.name]} size={size} color={color} />;
      },
    })}>
      <Tabs.Screen name="Home" component={HomeScreen} options={{ title: 'Annalakshmi' }} />
      <Tabs.Screen name="Shifts" component={ShiftsScreen} />
      {/* Parties tab reuses the cooking-parties screen; detail routes are on the stack. */}
      <Tabs.Screen name="Parties" component={CookingPartiesScreen} options={{ title: 'Cooking parties' }} />
      <Tabs.Screen name="Profile" component={ProfilePrivacyScreen} options={{ title: 'Profile & privacy' }} />
    </Tabs.Navigator>
  );
}

export function RootNavigator() {
  const { user, restoring, needsOnboarding, finishOnboarding } = useAuth();
  if (restoring) {
    return <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.cream }}>
      <ActivityIndicator color={colors.purple} size="large" />
    </View>;
  }
  // Three app states: signed out, new user onboarding, signed in.
  // Switching state here is what moves the user between flows.
  return (
    <NavigationContainer linking={user ? undefined : linking}>
      {!user ? (
        <AuthStack.Navigator screenOptions={headerOptions}>
          <AuthStack.Screen name="PublicSignup" component={PublicSignupScreen} options={{ title: 'Annalakshmi' }} />
          <AuthStack.Screen name="SignIn" component={SignInScreen} options={{ title: 'Sign in' }} />
          <AuthStack.Screen name="OtpVerify" component={OtpVerifyScreen} options={{ title: 'WhatsApp code' }} />
        </AuthStack.Navigator>
      ) : needsOnboarding ? (
        <OnboardingStack.Navigator screenOptions={headerOptions}>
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
          <MainStack.Screen name="ShiftOffer" component={ShiftOfferScreen} options={{ title: 'Shift offers' }} />
          <MainStack.Screen name="Waitlist" component={WaitlistScreen} />
          <MainStack.Screen name="CookingParties" component={CookingPartiesScreen} options={{ title: 'Cooking parties' }} />
          <MainStack.Screen name="MenuPartyCard" component={MenuPartyCardScreen} options={{ title: 'Menu / party card' }} />
          <MainStack.Screen name="DeliveryRun" component={DeliveryRunScreen} options={{ title: 'Delivery run' }} />
          <MainStack.Screen name="Recognition" component={RecognitionScreen} options={{ title: 'Recognition & awards' }} />
          <MainStack.Screen name="AddMembers" options={{ title: 'Family members' }}>
            {({ navigation }) => <AddMembersScreen onDone={() => navigation.goBack()} />}
          </MainStack.Screen>
          <MainStack.Screen name="AddShelter" component={AddShelterScreen} options={{ title: 'Add a shelter' }} />
        </MainStack.Navigator>
      )}
    </NavigationContainer>
  );
}
