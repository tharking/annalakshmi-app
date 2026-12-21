import React, { useEffect, useState } from 'react';
import { Text } from 'react-native';
import { api, IS_STAGING } from '../api/client';
import { Button, Card, LogoHeader, Notice, Screen, TextField } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { FALLBACK_SHELTERS } from '../data/shelters';
import type { Program } from '../api/types';
import type { AuthScreenProps } from '../navigation/types';
import { typography } from '../theme';
import { looksLikePhone } from '../utils/format';

/**
 * Landing screen for public signup links shared on Facebook / Instagram /
 * WhatsApp. Links carry the program being joined:
 *   annalakshmi://signup/sewa-annalakshmi/sophias-way
 * Legacy shelter-only links (annalakshmi://signup/sophias-way) resolve
 * to the default Sewa Annalakshmi program.
 */
export function PublicSignupScreen({ route, navigation }: AuthScreenProps<'PublicSignup'>) {
  const { setPendingSignup } = useAuth();
  const first = route.params?.programSlug;
  const shelterSlug = route.params?.shelterSlug;
  const [program, setProgram] = useState<Program | undefined>();
  const [resolvedShelter, setResolvedShelter] = useState<string | undefined>(shelterSlug);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!first) return;
      try {
        // Two segments (or a known program slug): program signup link.
        const info = await api.publicProgram(first);
        if (!cancelled) {
          setProgram(info);
          setPendingSignup({ programSlug: info.slug, shelterSlug });
        }
      } catch {
        // One segment that is not a program: legacy shelter-only link.
        try {
          const info = await api.legacySignupProgram(first);
          if (!cancelled) {
            setProgram(info);
            setResolvedShelter(info.selected_shelter_slug ?? first);
            setPendingSignup({
              programSlug: info.slug,
              shelterSlug: info.selected_shelter_slug ?? first,
            });
          }
        } catch { /* offline: fall back to the starting list below */ }
      }
    })();
    return () => { cancelled = true; };
  }, [first, shelterSlug, setPendingSignup]);

  const shelters = program?.shelters?.length ? program.shelters : FALLBACK_SHELTERS;
  const shelter = shelters.find((sh) => sh.slug === resolvedShelter);
  const params = {
    programSlug: program?.slug ?? (shelterSlug ? first : undefined),
    shelterSlug: resolvedShelter,
  };
  return (
    <Screen>
      <LogoHeader />
      <Text style={typography.title}>Cook a meal. Serve with love.</Text>
      <Text style={typography.body}>
        {program
          ? `You are joining ${program.brand_name ?? program.name}` +
            `${program.city ? ` in ${program.city}` : ''}. ` +
            (program.tagline ? `${program.tagline}. ` : '')
          : 'Annalakshmi families prepare and deliver home-cooked meals to local shelters. '}
        Families serve about 2 to 3 Sundays a year. We message your
        family on WhatsApp with a Sunday you can serve, and you can say
        yes, say no, or pick another Sunday. If we already have your
        family on our list, signing in with your WhatsApp number brings
        back your past service.
      </Text>
      <Card>
        <Text style={typography.heading}>
          {shelter ? `Serving ${shelter.name}` : 'Shelters we serve'}
        </Text>
        <Text style={typography.body}>
          {shelter ? 'You followed a signup link for this shelter.'
            : shelters.map((sh) => sh.name).join('  ·  ')}
        </Text>
        <Text style={typography.small}>
          No Sunday open right now? Join the waitlist and we will message
          you when one opens, or cook together with another family. That
          counts as serving too.
        </Text>
      </Card>
      <Button title="Sign up with WhatsApp"
        onPress={() => navigation.navigate('SignIn', params)} />
      <Button title="I already have an account" variant="ghost"
        onPress={() => navigation.navigate('SignIn', params)} />
    </Screen>
  );
}

/** Staging-only sign-in help. Rendered only in staging builds
 * (EXPO_PUBLIC_APP_ENVIRONMENT=staging); production never shows it.
 * While WhatsApp is not connected, staging shows/prefills the login
 * code for any number (Kamal, Dec 20, 2026), so anyone with the
 * staging link can sign in as any number: never share it publicly.
 * Demo shortcut buttons remain until the real-data import replaces
 * demo accounts, then they can be removed. */
export function StagingDemoCard({ onPick }: { onPick?: (phone: string) => void }) {
  if (!IS_STAGING) return null;
  const accounts: [string, string][] = [
    ['Organizer (all shelters + setup)', '+15550100002'],
    ['Organizer', '+15550100001'],
    ['Volunteer family', '+15550100005'],
  ];
  return (
    <Card>
      <Text style={typography.heading}>Staging only — not the live app</Text>
      <Text style={typography.body}>
        Staging only — code shown because WhatsApp is not connected
        yet. Enter your own number: after you tap Send, your code
        appears on the next screen, already filled in. Anyone with
        this link can sign in as any number on staging, so do not
        share it publicly. Demo shortcuts:
      </Text>
      {accounts.map(([label, phone]) => (
        <Button key={phone} variant="secondary"
          title={`${label}: ${phone}`}
          onPress={() => onPick?.(phone)} />
      ))}
    </Card>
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
      const result = await api.requestOtp(phone.trim(), route.params?.programSlug);
      navigation.navigate('OtpVerify', {
        ...route.params, phone: phone.trim(),
        // Shown code: dev builds (DEBUG backend) or staging builds
        // (staging backend, any number). Never production.
        devCode: __DEV__ ? result.dev_code
          : IS_STAGING ? result.staging_demo_code : undefined,
      });
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send the code.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Sign in</Text>
      <Text style={typography.body}>
        {IS_STAGING
          ? 'Staging only: enter your number and tap Send. Your code ' +
            'appears on the next screen, already filled in, because ' +
            'WhatsApp is not connected yet.'
          : 'We will send a one-time code to your WhatsApp. There is ' +
            'no password, and we never send SMS codes.'}
      </Text>
      <StagingDemoCard onPick={setPhone} />
      <TextField label="Mobile number (WhatsApp)" value={phone} onChangeText={setPhone}
        keyboardType="phone-pad" autoComplete="tel" placeholder="+1 425 555 0123"
        hint="Use the number your family coordinates on." />
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={IS_STAGING ? "Send code" : "Send WhatsApp code"} onPress={sendCode} loading={busy} />
    </Screen>
  );
}

export function OtpVerifyScreen({ route, navigation }: AuthScreenProps<'OtpVerify'>) {
  const { phone } = route.params;
  const { signInWithOtp } = useAuth();
  // Shown code (DEBUG dev builds, or staging any number): notice
  // below and prefilled so sign-in needs no WhatsApp delivery yet.
  const showDemoCode = __DEV__ || IS_STAGING;
  const [devCode, setDevCode] = useState<string | undefined>(
    showDemoCode ? route.params.devCode : undefined);
  const [code, setCode] = useState(
    showDemoCode ? route.params.devCode ?? '' : '');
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
    try {
      const result = await api.requestOtp(phone, route.params.programSlug);
      const demo = __DEV__ ? result.dev_code
        : IS_STAGING ? result.staging_demo_code : undefined;
      if (demo) {
        setDevCode(demo); setCode(demo);
        setNotice('A new staging code is shown below.');
      } else {
        if (showDemoCode) setDevCode(undefined); // clear stale shown code
        setNotice(IS_STAGING
          ? 'No staging code came back. Try Resend again.'
          : 'A new code was sent on WhatsApp.');
      }
    }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not resend the code.'); }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Enter your code</Text>
      <Text style={typography.body}>
        {IS_STAGING
          ? `Staging only — code for ${phone} shown because WhatsApp ` +
            'is not connected yet. It is already filled in below.'
          : `We sent a one-time code to ${phone} on WhatsApp.`}
      </Text>
      {showDemoCode && devCode ? (
        <Notice message={`${IS_STAGING ? 'Staging' : 'Demo'} code (not sent on WhatsApp): ${devCode}`} />
      ) : null}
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
