import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator, Image, Keyboard, Linking, PixelRatio, Platform, Pressable,
  ScrollView, StyleSheet, Text, TextInput, View, useWindowDimensions,
} from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { api, API_BASE_URL, ApiError, IS_STAGING } from '../api/client';
import { Button, Card, CodeBoxes, LogoHeader, Notice, Screen } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import type { Program } from '../api/types';
import type { AuthScreenProps } from '../navigation/types';
import { colors, fonts, radius, typography } from '../theme';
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
 * Approved modest-headline relative layout (Kamal, Dec 25).
 * Every size derives from the full available height/width; the
 * only fixed numbers are clamp guardrails and flex ratios. Five
 * flex spacers absorb leftover height, so logo, phone,
 * description, and footer always fit. When the keyboard opens
 * the layout does not shrink or change: the page scrolls up so
 * the phone block sits above the keyboard (Kamal, Dec 25).
 */
const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, v));

function useSigninLayout() {
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const [keyboardH, setKeyboardH] = useState(0);
  useEffect(() => {
    const showEvent = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEvent = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const show = Keyboard.addListener(showEvent, (e) =>
      setKeyboardH(e.endCoordinates.height));
    const hide = Keyboard.addListener(hideEvent, () => setKeyboardH(0));
    return () => { show.remove(); hide.remove(); };
  }, []);
  // Layout tokens always come from the full height, keyboard or
  // not: nothing shrinks when the keyboard opens. The keyboard
  // height only becomes scroll padding (both platforms; Android
  // edge-to-edge overlays the keyboard instead of resizing).
  const availH = Math.max(0, height - insets.top - insets.bottom);
  const fontScale = Math.min(PixelRatio.getFontScale(), 1.3);
  const font = (v: number, lo: number, hi: number) =>
    clamp(v, lo, hi) * fontScale;
  const inputH = clamp(0.078 * availH, 50, 64);
  return {
    availH,
    keyboardH,
    keyboardPad: keyboardH,
    sidePadding: clamp(0.06 * width, 16, 28),
    logo: Math.min(clamp(0.32 * availH, 118, 292), 0.88 * width),
    headline: font(0.0235 * availH, 16, 20),
    body: font(0.0195 * availH, 13, 16.5),
    inputH,
    inputFont: font(0.025 * availH, 17, 21),
    arrow: 0.82 * inputH,
    whatsapp: font(0.017 * availH, 11.5, 15),
    footerLogo: clamp(0.045 * availH, 26, 40),
    footerText: font(0.5 * clamp(0.045 * availH, 26, 40), 13, 19),
    innerGap: clamp(0.12 * inputH, 6, 10),
    maxTextWidth: Math.min(0.84 * width, 560),
  };
}

/**
 * The one entry screen for everyone: bigger Annalakshmi logo,
 * centred phone widget, simple concept line below the number,
 * by Sewa Seattle at the end. All centred. No shelter names,
 * no sign-in/sign-up choice.
 */
function PhoneEntry({ busy, error, onSubmit }: {
  busy: boolean; error?: string;
  onSubmit: (phoneE164: string) => Promise<void>;
}) {
  const [phone, setPhone] = useState('');
  const [focused, setFocused] = useState(false);
  const [localError, setLocalError] = useState<string | undefined>();
  const L = useSigninLayout();
  const scrollRef = useRef<ScrollView>(null);
  const phoneBlock = useRef({ y: 0, height: 0 });
  // Scroll up (layout unchanged) so the phone block, arrow, and
  // WhatsApp note sit above the keyboard with a small relative
  // margin; scroll back to the top when the keyboard closes.
  useEffect(() => {
    if (L.keyboardH > 0 && focused) {
      const visibleH = L.availH - L.keyboardH;
      const blockBottom = phoneBlock.current.y + phoneBlock.current.height;
      const y = Math.max(0, blockBottom + 0.02 * L.availH - visibleH);
      scrollRef.current?.scrollTo({ y, animated: true });
    } else if (L.keyboardH === 0) {
      scrollRef.current?.scrollTo({ y: 0, animated: true });
    }
  }, [L.keyboardH, L.availH, focused]);
  const digits = phone.replace(/\D/g, '');
  const complete = digits.length === 10;
  const submit = () => {
    if (busy) return;
    if (!complete) {
      setLocalError('Enter your 10-digit mobile number.');
      return;
    }
    setLocalError(undefined);
    void onSubmit(`+1${digits}`);
  };
  const shownError = localError ?? error;
  return (
    <SafeAreaView style={styles.entryScreen} edges={['top', 'bottom', 'left', 'right']}>
      <ScrollView
        ref={scrollRef}
        style={styles.entryScroll}
        contentContainerStyle={{ paddingBottom: L.keyboardPad }}
        keyboardShouldPersistTaps="handled"
        showsVerticalScrollIndicator={false}>
      <View
        style={[styles.entry, { minHeight: L.availH,
          paddingHorizontal: L.sidePadding }]}>
        <View style={{ flex: 1.15 }} />
        <Image source={require('../../assets/annalakshmi-logo.png')}
          style={{ width: L.logo, height: L.logo, alignSelf: 'center',
            // Asset has more transparent padding below than above;
            // shift down so the visual gap equals the flex gap.
            transform: [{ translateY: 0.066 * L.logo }] }}
          resizeMode="contain" accessibilityLabel="Annalakshmi logo" />
        <View style={{ flex: 1 }} />
        <View style={{ gap: L.innerGap }}
          onLayout={(e) => {
            phoneBlock.current = {
              y: e.nativeEvent.layout.y,
              height: e.nativeEvent.layout.height,
            };
          }}>
          <Text style={[typography.body, { textAlign: 'center' }]}>
            Cook or deliver meals for local shelters. Sign in or create an account
            with a WhatsApp code sent to your mobile number.
          </Text>
          <Text accessibilityRole="link"
            style={[typography.bodyStrong, { textAlign: 'center', color: colors.purple,
              textDecorationLine: 'underline', paddingVertical: 10 }]}
            onPress={() => void Linking.openURL(
              API_BASE_URL.replace(/\/api\/v1\/?$/, '') + '/privacy/',
            ).catch(() => setLocalError('Could not open the privacy policy.'))}>
            How we use your number
          </Text>
          <View style={[styles.phoneRow, focused && styles.phoneRowFocused,
            { minHeight: L.inputH, paddingRight: L.innerGap,
              paddingLeft: L.sidePadding * 0.75, gap: L.innerGap }]}>
            <Text maxFontSizeMultiplier={2} accessibilityElementsHidden
              style={[styles.prefix, { fontSize: L.inputFont * 0.9 }]}>+1</Text>
            <TextInput
              value={phone}
              onChangeText={(value) => { setPhone(formatUsPhone(value)); setLocalError(undefined); }}
              onFocus={() => setFocused(true)}
              onBlur={() => setFocused(false)}
              keyboardType="phone-pad" autoComplete="tel" textContentType="telephoneNumber"
              placeholder="Your mobile number" placeholderTextColor={colors.muted}
              accessibilityLabel="Mobile number"
              accessibilityHint="Enter your 10-digit US mobile number"
              returnKeyType="go" onSubmitEditing={submit}
              maxLength={12} maxFontSizeMultiplier={2}
              style={[styles.phoneInput, { fontSize: L.inputFont }]} />
            <Pressable onPress={submit} disabled={busy}
              accessibilityRole="button" accessibilityLabel="Send WhatsApp code"
              accessibilityState={{ disabled: busy, busy }}
              hitSlop={6}
              style={({ pressed }) => [
                styles.arrow,
                { width: L.arrow, height: L.arrow, borderRadius: L.arrow / 2 },
                complete ? styles.arrowReady : styles.arrowIdle,
                pressed && styles.arrowPressed,
              ]}>
              {busy
                ? <ActivityIndicator color="#fff" />
                : <Ionicons name="arrow-forward" size={L.arrow * 0.46} color="#fff"
                    accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />}
            </Pressable>
          </View>
          <View style={[styles.whatsappRow, { gap: L.innerGap * 0.75 }]}>
            <Ionicons name="logo-whatsapp" size={L.whatsapp * 1.15} color="#1E7B34"
              accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />
            <Text maxFontSizeMultiplier={2}
              style={[styles.whatsappText, { fontSize: L.whatsapp }]}>
              We'll send a WhatsApp code to this number.
            </Text>
          </View>
        </View>
        <Text style={[typography.small, { textAlign: 'center' }]}>
          No WhatsApp? Ask your Sewa Seattle organizer for help volunteering.
        </Text>
        {shownError ? <Notice message={shownError} tone="error" /> : null}
        <View style={{ flex: 0.9 }} />
        <View style={[styles.intro, { gap: L.innerGap, maxWidth: L.maxTextWidth }]}>
          <Text maxFontSizeMultiplier={2}
            style={[styles.introTitle, { fontSize: L.headline,
              lineHeight: L.headline * 1.25 }]}>
            Cook together. Serve with love.
          </Text>
          <Text maxFontSizeMultiplier={2}
            style={[styles.introBody, { fontSize: L.body,
              lineHeight: L.body * 1.3 }]}>
            Families host cooking parties and deliver warm meals to
            neighbors in need.
          </Text>
        </View>
        <View style={{ flex: 1 }} />
        <View style={[styles.sewaRow, { gap: L.innerGap }]}
          accessibilityLabel="Annalakshmi by Sewa Seattle">
          <Text maxFontSizeMultiplier={2}
            style={[styles.byline, { fontSize: L.footerText }]}>by</Text>
          <Image source={require('../../assets/sewa-seattle-logo.jpg')}
            style={{ width: L.footerLogo, height: L.footerLogo,
              borderRadius: L.footerLogo * 0.18 }}
            resizeMode="contain" accessibilityLabel="Sewa Seattle logo" />
          <Text maxFontSizeMultiplier={2}
            style={[styles.bylineStrong, { fontSize: L.footerText }]}>
            Sewa Seattle
          </Text>
        </View>
        <View style={{ flex: 0.65 }} />
      </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  entryScreen: { flex: 1, backgroundColor: colors.paper },
  entryScroll: { flex: 1 },
  entry: { width: '100%', maxWidth: 720, alignSelf: 'center' },
  intro: { alignItems: 'center', alignSelf: 'center' },
  introTitle: {
    fontFamily: fonts.semibold, color: colors.purpleDeep, textAlign: 'center',
  },
  introBody: {
    fontFamily: fonts.regular, color: colors.muted, textAlign: 'center',
  },
  phoneRow: {
    flexDirection: 'row', alignItems: 'center',
    backgroundColor: colors.inputFill, borderWidth: 1.5,
    borderColor: 'transparent', borderRadius: radius.lg,
  },
  phoneRowFocused: { borderColor: colors.purple, backgroundColor: colors.surface },
  prefix: { fontFamily: fonts.semibold, color: colors.muted },
  phoneInput: {
    flex: 1, fontFamily: fonts.semibold, letterSpacing: 0.5,
    color: colors.text, paddingVertical: 0, textAlign: 'center',
  },
  arrow: { alignItems: 'center', justifyContent: 'center' },
  arrowReady: { backgroundColor: colors.purple },
  arrowIdle: { backgroundColor: colors.purpleLight, opacity: 0.55 },
  arrowPressed: { opacity: 0.8 },
  whatsappRow: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
  },
  whatsappText: { color: '#1E7B34', textAlign: 'center' },
  sewaRow: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center',
  },
  byline: {
    fontFamily: fonts.regular, fontStyle: 'italic', color: colors.purpleDeep,
  },
  bylineStrong: { fontFamily: fonts.bold, color: colors.purpleDeep },
});

/**
 * Landing screen for public signup links shared on Facebook / Instagram /
 * WhatsApp. Links carry the program being joined:
 *   annalakshmi://signup/sewa-annalakshmi/sophias-way
 * Legacy shelter-only links (annalakshmi://signup/sophias-way) resolve
 * to the default Annalakshmi by Sewa Seattle.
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
