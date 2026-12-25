import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { api, ApiError, IS_STAGING } from '../api/client';
import { Button, Card, CodeBoxes, LogoHeader, Notice, Screen } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import type { Program } from '../api/types';
import type { AuthScreenProps } from '../navigation/types';
import { colors, fonts, radius, shadow, spacing, typography } from '../theme';
import { signupFromWebUrl } from '../utils/signupLink';

/**
 * US numbers only (Kamal, Dec 25): volunteers type the 10 digits and
 * the field formats them xxx-xxx-xxxx as they go. Pasting a full
 * +1 number works too; the country code is shown as a fixed +1
 * prefix and added back before the code is requested, so the
 * backend still receives +1xxxxxxxxxx (555 test numbers included).
 */
export function formatUsPhone(value: string): string {
  let digits = value.replace(/\D/g, '');
  if (digits.length > 10 && digits.startsWith('1')) digits = digits.slice(1);
  digits = digits.slice(0, 10);
  if (digits.length <= 3) return digits;
  if (digits.length <= 6) return `${digits.slice(0, 3)}-${digits.slice(3)}`;
  return `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}`;
}

/**
 * The one entry screen for everyone (Kamal, Dec 22 + Dec 25):
 * branding is the highlight on top (full transparent Annalakshmi
 * logo with tagline and the by Sewa Seattle lockup), then the
 * phone widget, then what the app does as a contrasting widget
 * card below the number (designer-mock treatment: deep purple
 * surface, gold eyebrow, Host / Join / Deliver tiles). No shelter
 * names, no sign-in/sign-up choice.
 */
const INTRO_TILES = [
  { icon: 'home-outline', label: 'Host', body: 'a cooking party' },
  { icon: 'people-outline', label: 'Join', body: 'cook together' },
  { icon: 'car-outline', label: 'Deliver', body: 'warm meals' },
] as const;
function PhoneEntry({ busy, error, onSubmit }: {
  busy: boolean; error?: string;
  onSubmit: (phoneE164: string) => Promise<void>;
}) {
  const [phone, setPhone] = useState('');
  const [focused, setFocused] = useState(false);
  const [localError, setLocalError] = useState<string | undefined>();
  const digits = phone.replace(/\D/g, '');
  const complete = digits.length === 10;
  const submit = () => {
    if (busy) return;
    if (!complete) {
      setLocalError('Enter your 10-digit mobile number, like 425-555-0123.');
      return;
    }
    setLocalError(undefined);
    void onSubmit(`+1${digits}`);
  };
  const shownError = localError ?? error;
  return (
    <Screen>
      <LogoHeader compact={false} />
      <View style={styles.field}>
        <Text style={styles.label}>Mobile number</Text>
        <View style={[styles.phoneRow, focused && styles.phoneRowFocused]}>
          <Text style={styles.prefix} accessibilityElementsHidden>+1</Text>
          <TextInput
            value={phone}
            onChangeText={(value) => { setPhone(formatUsPhone(value)); setLocalError(undefined); }}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            keyboardType="phone-pad" autoComplete="tel" textContentType="telephoneNumber"
            placeholder="425-555-0123" placeholderTextColor={colors.muted}
            accessibilityLabel="Mobile number"
            accessibilityHint="Enter your 10-digit US mobile number"
            returnKeyType="go" onSubmitEditing={submit}
            maxLength={12} style={styles.phoneInput} />
          <Pressable onPress={submit} disabled={busy}
            accessibilityRole="button" accessibilityLabel="Send WhatsApp code"
            accessibilityState={{ disabled: busy, busy }}
            hitSlop={6}
            style={({ pressed }) => [
              styles.arrow,
              complete ? styles.arrowReady : styles.arrowIdle,
              pressed && styles.arrowPressed,
            ]}>
            {busy
              ? <ActivityIndicator color="#fff" />
              : <Ionicons name="arrow-forward" size={24} color="#fff"
                  accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />}
          </Pressable>
        </View>
        <View style={styles.whatsappRow}>
          <Ionicons name="logo-whatsapp" size={16} color="#1E7B34"
            accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />
          <Text style={styles.whatsappText}>
            We will send a WhatsApp code to this number.
          </Text>
        </View>
      </View>
      {shownError ? <Notice message={shownError} tone="error" /> : null}
      <View style={styles.introCard}>
        <Text style={styles.introEyebrow}>COOK TOGETHER. SERVE WITH LOVE.</Text>
        <Text style={styles.introBody}>
          Families host or join Sunday cooking parties and deliver
          warm meals to neighbors in need.
        </Text>
        <View style={styles.introTiles}>
          {INTRO_TILES.map((tile) => (
            <View key={tile.label} style={styles.introTile}>
              <View style={styles.introTileIcon}>
                <Ionicons name={tile.icon} size={20} color={colors.purpleDeep}
                  accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />
              </View>
              <Text style={styles.introTileLabel}>{tile.label}</Text>
              <Text style={styles.introTileBody}>{tile.body}</Text>
            </View>
          ))}
        </View>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  // Description widget below the number: deep purple surface so it
  // reads as a designed card against the cream page, gold eyebrow
  // like the Home widgets, three tinted action tiles.
  introCard: {
    backgroundColor: colors.purpleDeep, borderRadius: radius.lg,
    padding: spacing.md, gap: spacing.sm, marginTop: spacing.sm,
    ...shadow,
  },
  introEyebrow: {
    fontFamily: fonts.bold, fontSize: 12, lineHeight: 16,
    letterSpacing: 1.1, color: colors.goldLight,
  },
  introBody: {
    fontFamily: fonts.regular, fontSize: 16, lineHeight: 23,
    color: colors.surface,
  },
  introTiles: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.xs },
  introTile: {
    flex: 1, backgroundColor: colors.purple, borderRadius: radius.md,
    padding: spacing.sm, gap: 2,
  },
  introTileIcon: {
    width: 36, height: 36, borderRadius: 18,
    backgroundColor: colors.goldLight,
    alignItems: 'center', justifyContent: 'center', marginBottom: spacing.xs,
  },
  introTileLabel: {
    fontFamily: fonts.bold, fontSize: 15, lineHeight: 20,
    color: colors.surface,
  },
  introTileBody: {
    fontFamily: fonts.regular, fontSize: 12.5, lineHeight: 17,
    color: colors.purpleTint,
  },
  field: { gap: spacing.sm, marginTop: -spacing.sm },
  label: { fontFamily: fonts.semibold, fontSize: 14, color: colors.text },
  phoneRow: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
    backgroundColor: colors.inputFill, borderWidth: 1.5,
    borderColor: 'transparent', borderRadius: radius.lg,
    paddingLeft: spacing.md, paddingRight: 6, paddingVertical: 6,
    minHeight: 64,
  },
  phoneRowFocused: { borderColor: colors.purple, backgroundColor: colors.surface },
  prefix: {
    fontFamily: fonts.semibold, fontSize: 18, color: colors.muted,
  },
  phoneInput: {
    flex: 1, fontFamily: fonts.semibold, fontSize: 20,
    letterSpacing: 0.5, color: colors.text, minHeight: 52,
    paddingVertical: 0,
  },
  arrow: {
    width: 52, height: 52, borderRadius: 26,
    alignItems: 'center', justifyContent: 'center',
  },
  arrowReady: { backgroundColor: colors.purple },
  arrowIdle: { backgroundColor: colors.purpleLight, opacity: 0.55 },
  arrowPressed: { opacity: 0.8 },
  whatsappRow: {
    flexDirection: 'row', alignItems: 'center', gap: 6,
    paddingHorizontal: 2,
  },
  whatsappText: { ...typography.small, flex: 1 },
});

/**
 * Landing screen for public signup links shared on Facebook / Instagram /
 * WhatsApp. Links carry the program being joined:
 *   annalakshmi://signup/sewa-annalakshmi/sophias-way
 * Legacy shelter-only links (annalakshmi://signup/sophias-way) resolve
 * to the default Sewa Annalakshmi program.
 */
export function PublicSignupScreen({ route, navigation }: AuthScreenProps<'PublicSignup'>) {
  const { setPendingSignup } = useAuth();
  const fromUrl = signupFromWebUrl();
  const first = route.params?.programSlug ?? fromUrl.programSlug;
  const shelterSlug = route.params?.shelterSlug ?? fromUrl.shelterSlug;
  const [program, setProgram] = useState<Program | undefined>();
  const [resolvedShelter, setResolvedShelter] = useState<string | undefined>(shelterSlug);
  // A link that matches nothing is dropped silently: the initial
  // page stays branding + phone + arrow, and continuing still works.
  const [linkFailed, setLinkFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!first) return;
      setLinkFailed(false);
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
          const notFound = legacyError instanceof ApiError
            && legacyError.status === 404;
          if (notFound) { setLinkFailed(true); setPendingSignup({}); }
        }
      }
    })();
    return () => { cancelled = true; };
  }, [first, shelterSlug, setPendingSignup]);

  const params = linkFailed
    ? { programSlug: undefined, shelterSlug: undefined }
    : {
      programSlug: program?.slug ?? (shelterSlug ? first : undefined),
      shelterSlug: resolvedShelter,
    };
  // One entry for everyone (Kamal, Dec 22): no sign-in/sign-up
  // choice. Phone + WhatsApp code only; after verify, role/family
  // profile routes to organizer home, family home, or joining.
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const sendCode = async (normalized: string) => {
    setBusy(true); setError(undefined);
    try {
      const result = await api.requestOtp(normalized, params.programSlug);
      navigation.navigate('OtpVerify', {
        ...params, phone: normalized,
        // Backend returns a shown code only in dev, or in staging
        // while no real WhatsApp provider sends. With the cloud
        // provider there is no code here: it was sent on WhatsApp.
        devCode: result.test_code ?? result.dev_code ?? result.staging_demo_code,
        isTestNumber: Boolean(result.is_test_number),
      });
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send the code.'); }
    finally { setBusy(false); }
  };
  return <PhoneEntry busy={busy} error={error} onSubmit={sendCode} />;
}

/** Staging-only sign-in help. Rendered only in staging builds
 * (EXPO_PUBLIC_APP_ENVIRONMENT=staging); production never shows it.
 * The login code is sent on WhatsApp to your own number; it is
 * not shown in the app. Real accounts only: no demo shortcuts
 * (removed Dec 20, 2026, with the real-data import). */
export function StagingDemoCard() {
  if (!IS_STAGING) return null;
  return (
    <Card>
      <Text style={typography.heading}>Preview only — not the live app</Text>
      <Text style={typography.body}>
        Enter your own number: we send a one-time code on WhatsApp
        to that number, and you enter it on the next screen.
      </Text>
    </Card>
  );
}

export function SignInScreen({ route, navigation }: AuthScreenProps<'SignIn'>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const sendCode = async (normalized: string) => {
    setBusy(true); setError(undefined);
    try {
      const result = await api.requestOtp(normalized, route.params?.programSlug);
      navigation.navigate('OtpVerify', {
        ...route.params, phone: normalized,
        // Shown code: dev builds (DEBUG backend) or staging builds
        // (staging backend, any number). Never production.
        // Backend returns a shown code only in dev, or in staging
        // while no real WhatsApp provider sends. With the cloud
        // provider there is no code here: it was sent on WhatsApp.
        devCode: result.test_code ?? result.dev_code ?? result.staging_demo_code,
        isTestNumber: Boolean(result.is_test_number),
      });
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not send the code.'); }
    finally { setBusy(false); }
  };
  return <PhoneEntry busy={busy} error={error} onSubmit={sendCode} />;
}

export function OtpVerifyScreen({ route, navigation }: AuthScreenProps<'OtpVerify'>) {
  const phone = route.params?.phone ?? '';
  const { signInWithOtp } = useAuth();
  // Shown code only if the backend returned one (dev, or staging
  // with no real WhatsApp provider). With the cloud provider the
  // code was sent on WhatsApp and nothing is prefilled.
  const showDemoCode = Boolean(route.params?.devCode);
  const [devCode, setDevCode] = useState<string | undefined>(
    showDemoCode ? route.params?.devCode : undefined);
  const [code, setCode] = useState(
    showDemoCode ? route.params?.devCode ?? '' : '');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  // Codes are 6 digits; the server allows a new code every 60s.
  // Show that wait instead of letting Resend fail with an error.
  const [resendIn, setResendIn] = useState(showDemoCode ? 0 : 60);
  useEffect(() => {
    if (resendIn <= 0) return;
    const timer = setTimeout(() => setResendIn((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [resendIn]);
  const verify = async (value = code) => {
    if (busy) return;
    if (!/^\d{6}$/.test(value.trim())) {
      setError('Enter the 6-digit code from WhatsApp. Digits only.');
      return;
    }
    setBusy(true); setError(undefined);
    // On success the root navigator swaps to onboarding (new user) or the app.
    try { await signInWithOtp(phone, value.trim()); }
    catch (e) { setError(e instanceof Error ? e.message : 'That code did not work.'); setBusy(false); }
  };
  const onCodeChange = (value: string) => {
    if (/[^\d\s-]/.test(value)) {
      setError('Digits only. Enter the 6-digit code from WhatsApp.');
    }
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
      const result = await api.requestOtp(phone, route.params?.programSlug);
      const demo = result.test_code ?? result.dev_code ?? result.staging_demo_code;
      setResendIn(demo ? 0 : 60);
      if (demo) {
        setDevCode(demo); setCode(demo);
        setNotice('A new code is shown below.');
      } else {
        setDevCode(undefined); // clear any stale shown code
        setNotice('Code sent on WhatsApp.');
      }
    }
    catch (e) {
      const message = e instanceof Error ? e.message : 'Could not resend the code.';
      const wait = /wait (\d+)s/.exec(message);
      if (wait) setResendIn(Number(wait[1]));
      setError(message);
    }
  };
  if (!phone) {
    // Direct /verify link with no number in route params (phone is
    // never in the URL, #11): send them to phone entry, no dead end.
    return (
      <Screen>
        <LogoHeader compact />
        <Text style={typography.title}>Enter your phone number first</Text>
        <Text style={typography.body}>
          We send your sign-in code on WhatsApp.
        </Text>
        <Button title="Enter mobile number" onPress={() => navigation.navigate('SignIn')} />
      </Screen>
    );
  }
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Enter your code</Text>
      <Text style={typography.body}>
        {route.params?.isTestNumber
          ? `Test number ${phone}: no WhatsApp message was sent. `
            + 'The code is filled in below.'
          : devCode
            ? `Code for ${phone} is filled in below.`
            : `Code sent on WhatsApp to ${phone}.`}
      </Text>
      {route.params?.isTestNumber ? (
        <Notice message="Test number — staging/local only. No WhatsApp sent." />
      ) : showDemoCode && devCode ? (
        <Notice message="Code filled in below." />
      ) : null}
      <CodeBoxes value={code} onChangeText={onCodeChange} autoFocus={!devCode} />
      <Text style={typography.small}>
        {busy ? 'Checking your code…'
          : 'WhatsApp only, no text message. The code expires in '
            + '10 minutes. Enter all 6 digits and we check it right away.'}
      </Text>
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
