import React, { useState } from 'react';
import { Text } from 'react-native';
import { api } from '../api/client';
import { Button, Card, LogoHeader, Notice, Screen, TextField } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { FALLBACK_SHELTERS } from '../data/shelters';
import type { AuthScreenProps } from '../navigation/types';
import { typography } from '../theme';
import { looksLikePhone } from '../utils/format';

/**
 * Landing screen for public signup links shared on Facebook / Instagram /
 * WhatsApp, e.g. annalakshmi://signup/sophias-way
 */
export function PublicSignupScreen({ route, navigation }: AuthScreenProps<'PublicSignup'>) {
  const slug = route.params?.shelterSlug;
  const shelter = FALLBACK_SHELTERS.find((s) => s.slug === slug);
  return (
    <Screen>
      <LogoHeader />
      <Text style={typography.title}>Cook a meal. Serve with love.</Text>
      <Text style={typography.body}>
        Annalakshmi families prepare and deliver home-cooked meals to local shelters
        about 2 to 3 times a year. Scheduling is fair and family based: we offer your
        family a date on WhatsApp, and you can accept, decline, or pick an alternate.
      </Text>
      <Card>
        <Text style={typography.heading}>{shelter ? `Serving ${shelter.name}` : 'Our starting shelters'}</Text>
        <Text style={typography.body}>
          {shelter ? 'You followed a signup link for this shelter.'
            : FALLBACK_SHELTERS.map((s) => s.name).join('  ·  ')}
        </Text>
        <Text style={typography.small}>
          No shift open right now? Join the waitlist, or join another family&apos;s
          cooking party. Joining a party counts as a service too.
        </Text>
      </Card>
      <Button title="Sign up with WhatsApp"
        onPress={() => navigation.navigate('SignIn', route.params)} />
      <Button title="I already have an account" variant="ghost"
        onPress={() => navigation.navigate('SignIn', route.params)} />
    </Screen>
  );
}

export function SignInScreen({ route, navigation }: AuthScreenProps<'SignIn'>) {
  const [phone, setPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const sendCode = async () => {
    if (!looksLikePhone(phone)) { setError('Please enter a valid mobile number, including country code.'); return; }
    setBusy(true); setError(undefined);
    try {
      await api.requestOtp(phone.trim());
      navigation.navigate('OtpVerify', { phone: phone.trim(), ...route.params });
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send the code.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Sign in</Text>
      <Text style={typography.body}>
        We will send a one-time code to your WhatsApp. There is no password,
        and we never send SMS codes.
      </Text>
      <TextField label="Mobile number (WhatsApp)" value={phone} onChangeText={setPhone}
        keyboardType="phone-pad" autoComplete="tel" placeholder="+1 425 555 0123"
        hint="Use the number your family coordinates on." />
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Send WhatsApp code" onPress={sendCode} loading={busy} />
    </Screen>
  );
}

export function OtpVerifyScreen({ route, navigation }: AuthScreenProps<'OtpVerify'>) {
  const { phone } = route.params;
  const { signInWithOtp } = useAuth();
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const verify = async () => {
    if (code.trim().length < 4) { setError('Enter the code from WhatsApp.'); return; }
    setBusy(true); setError(undefined);
    // On success the root navigator swaps to onboarding (new user) or the app.
    try { await signInWithOtp(phone, code.trim()); }
    catch (e) { setError(e instanceof Error ? e.message : 'That code did not work.'); setBusy(false); }
  };
  const resend = async () => {
    setError(undefined);
    try { await api.requestOtp(phone); setNotice('A new code was sent on WhatsApp.'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not resend the code.'); }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Enter your code</Text>
      <Text style={typography.body}>We sent a one-time code to {phone} on WhatsApp.</Text>
      <TextField label="One-time code" value={code} onChangeText={setCode}
        keyboardType="number-pad" autoComplete="one-time-code" placeholder="123456" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Verify and continue" onPress={verify} loading={busy} />
      <Button title="Resend code" variant="secondary" onPress={resend} />
      <Button title="Use a different number" variant="ghost" onPress={() => navigation.goBack()} />
    </Screen>
  );
}
