import React, { useEffect, useState } from 'react';
import { Text } from 'react-native';
import { api, ApiError, IS_STAGING } from '../api/client';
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
  // A link that matches nothing must say so, not silently fall back
  // to a generic list as if the link worked.
  const [linkFailed, setLinkFailed] = useState(false);
  const [linkOffline, setLinkOffline] = useState(false);
  const [linkDismissed, setLinkDismissed] = useState(false);
  const [resolveTick, setResolveTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!first || linkDismissed) return;
      setLinkFailed(false); setLinkOffline(false);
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
        } catch (legacyError) {
          if (cancelled) return;
          // 404 from both lookups: the link itself does not match.
          // Anything else (network/server): say we could not check.
          const notFound = legacyError instanceof ApiError
            && legacyError.status === 404;
          if (notFound) { setLinkFailed(true); setPendingSignup({}); }
          else setLinkOffline(true);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [first, shelterSlug, setPendingSignup, linkDismissed, resolveTick]);

  const shelters = program?.shelters?.length ? program.shelters : FALLBACK_SHELTERS;
  const shelter = linkDismissed
    ? undefined : shelters.find((sh) => sh.slug === resolvedShelter);
  const shelterMismatch = Boolean(
    !linkDismissed && program && resolvedShelter && !shelter);
  const params = linkDismissed || linkFailed
    ? { programSlug: undefined, shelterSlug: undefined }
    : {
      programSlug: program?.slug ?? (shelterSlug ? first : undefined),
      shelterSlug: shelterMismatch ? undefined : resolvedShelter,
    };
  const changeLink = () => {
    setLinkDismissed(true);
    setLinkFailed(false); setLinkOffline(false);
    setProgram(undefined); setResolvedShelter(undefined);
    setPendingSignup({});
  };
  // One entry for everyone (Kamal, Dec 22): no sign-in/sign-up
  // choice. Phone + WhatsApp code only; after verify, role/family
  // profile routes to organizer home, family home, or joining.
  const [phone, setPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const sendCode = async () => {
    if (!looksLikePhone(phone)) { setError('Please enter a valid mobile number, including country code.'); return; }
    setBusy(true); setError(undefined);
    try {
      const result = await api.requestOtp(phone.trim(), params.programSlug);
      navigation.navigate('OtpVerify', {
        ...params, phone: phone.trim(),
        devCode: __DEV__ ? result.dev_code
          : IS_STAGING ? result.staging_demo_code : undefined,
      });
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send the code.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <LogoHeader compact={false} />
      <Text style={typography.title}>Cook a meal. Serve with love.</Text>
      <Text style={typography.body}>
        Home-cooked meals for local shelters, 2–3 Sundays a year.
      </Text>
      <Text style={typography.small}>
        {(() => {
          const shown = shelter && !shelters.slice(0, 5).some((sh) => sh.slug === shelter.slug)
            ? [shelter, ...shelters.slice(0, 4)] : shelters.slice(0, 5);
          return shown.map((sh) => sh.name).join(' · ')
            + (shelters.length > shown.length ? ` · and ${shelters.length - shown.length} more` : '')
            + (shelter ? ` — you came for ${shelter.name}` : '');
        })()}
      </Text>
      {linkFailed ? (
        <Card>
          <Text style={typography.heading}>This signup link did not match</Text>
          <Text style={typography.body}>
            The link may be old or mistyped, so we have not picked a
            shelter for you. You can still continue below and choose
            your shelter after signing in, or ask whoever shared the
            link for a fresh one.
          </Text>
          <Button title="Change — continue without this link"
            variant="secondary" onPress={changeLink} />
        </Card>
      ) : null}
      {linkOffline ? (
        <Card>
          <Text style={typography.heading}>We could not check this link</Text>
          <Text style={typography.body}>
            Check your connection, then try again. Continuing below
            still works; you can choose your shelter after signing in.
          </Text>
          <Button title="Try checking the link again" variant="secondary"
            onPress={() => setResolveTick((t) => t + 1)} />
          <Button title="Change — continue without this link"
            variant="ghost" onPress={changeLink} />
        </Card>
      ) : null}
      {shelterMismatch ? (
        <Card>
          <Text style={typography.heading}>That shelter is not on this link</Text>
          <Text style={typography.body}>
            Joining {program?.brand_name ?? program?.name ?? 'Annalakshmi'} still
            works — pick your shelter after signing in instead.
          </Text>
          <Button title="Change shelter later" variant="secondary"
            onPress={() => {
              setResolvedShelter(undefined);
              setPendingSignup({ programSlug: program?.slug });
            }} />
        </Card>
      ) : null}
      <TextField label="Mobile number (WhatsApp)" value={phone} onChangeText={setPhone}
        keyboardType="phone-pad" autoComplete="tel" placeholder="+1 425 555 0123"
        hint="New or returning, same number. We send a one-time code on WhatsApp." />
      {error ? <Notice message={error} tone="error" /> : null}
      <Button icon="logo-whatsapp" title="Send WhatsApp code"
        onPress={sendCode} loading={busy} />
      <StagingDemoCard />
    </Screen>
  );
}

/** Staging-only sign-in help. Rendered only in staging builds
 * (EXPO_PUBLIC_APP_ENVIRONMENT=staging); production never shows it.
 * While WhatsApp is not connected, staging shows/prefills the login
 * code for any number (Kamal, Dec 20, 2026), so anyone with the
 * staging link can sign in as any number: never share it publicly.
 * Real accounts only: no demo shortcuts (removed Dec 20, 2026,
 * with the real-data import). */
export function StagingDemoCard() {
  if (!IS_STAGING) return null;
  return (
    <Card>
      <Text style={typography.heading}>Preview only — not the live app</Text>
      <Text style={typography.body}>
        Preview only — code shown because WhatsApp is not connected
        yet. Enter your own number: after you tap Send, your code
        appears on the next screen, already filled in. Anyone with
        this link can sign in as any number on staging, so do not
        share it publicly.
      </Text>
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
      <Text style={typography.title}>Continue</Text>
      <Text style={typography.body}>
        {IS_STAGING
          ? 'Enter your number and tap Send.'
          : 'We will send a one-time code to your WhatsApp. There is ' +
            'no password, and we never send SMS codes.'}
      </Text>
      <StagingDemoCard />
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
  // Codes are 6 digits; the server allows a new code every 60s.
  // Show that wait instead of letting Resend fail with an error.
  const [resendIn, setResendIn] = useState(IS_STAGING || __DEV__ ? 0 : 60);
  useEffect(() => {
    if (resendIn <= 0) return;
    const timer = setTimeout(() => setResendIn((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [resendIn]);
  const verify = async (value = code) => {
    if (value.trim().length !== 6) {
      setError('Enter the 6-digit code from WhatsApp.');
      return;
    }
    setBusy(true); setError(undefined);
    // On success the root navigator swaps to onboarding (new user) or the app.
    try { await signInWithOtp(phone, value.trim()); }
    catch (e) { setError(e instanceof Error ? e.message : 'That code did not work.'); setBusy(false); }
  };
  const onCodeChange = (value: string) => {
    const digits = value.replace(/\D/g, '').slice(0, 6);
    setCode(digits);
    setError(undefined);
    // Typing/pasting the full code verifies it; no extra tap.
    // (A prefilled preview code does not auto-verify on arrival.)
    if (digits.length === 6 && !busy) void verify(digits);
  };
  const resend = async () => {
    if (resendIn > 0) return;
    setError(undefined);
    try {
      const result = await api.requestOtp(phone, route.params.programSlug);
      setResendIn(IS_STAGING || __DEV__ ? 0 : 60);
      const demo = __DEV__ ? result.dev_code
        : IS_STAGING ? result.staging_demo_code : undefined;
      if (demo) {
        setDevCode(demo); setCode(demo);
        setNotice('A new code is shown below.');
      } else {
        if (showDemoCode) setDevCode(undefined); // clear stale shown code
        setNotice(IS_STAGING
          ? 'No code came back. Try Resend again.'
          : 'A new code was sent on WhatsApp.');
      }
    }
    catch (e) {
      const message = e instanceof Error ? e.message : 'Could not resend the code.';
      const wait = /wait (\d+)s/.exec(message);
      if (wait) setResendIn(Number(wait[1]));
      setError(message);
    }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Enter your code</Text>
      <Text style={typography.body}>
        {IS_STAGING
          ? `Code for •••${phone.slice(-4)} is filled in below.`
          : `We sent a one-time code to •••${phone.slice(-4)} on WhatsApp.`}
      </Text>
      {showDemoCode && devCode ? (
        <Notice message="Code filled in below." />
      ) : null}
      <TextField label="6-digit code" value={code} onChangeText={onCodeChange}
        keyboardType="number-pad" autoComplete="one-time-code" placeholder="123456"
        maxLength={6}
        hint={busy ? 'Checking your code…'
          : 'Enter all 6 digits and we check it right away.'} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Verify and continue" onPress={() => void verify()}
        loading={busy} disabled={code.length !== 6} />
      <Button title={resendIn > 0
          ? `Resend code in ${resendIn}s` : 'Resend code'}
        variant="secondary" onPress={resend} disabled={resendIn > 0} />
      <Button title="Use a different number" variant="ghost" onPress={() => navigation.goBack()} />
    </Screen>
  );
}
