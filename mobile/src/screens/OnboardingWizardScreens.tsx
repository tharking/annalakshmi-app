import React, { useEffect, useRef, useState } from 'react';
import {
  Image, Text, useWindowDimensions, View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { api, ApiError } from '../api/client';
import type {
  MemberBubble, OnboardingProgram, OnboardingState, OtherFamily,
} from '../api/onboardingTypes';
import {
  Button, Card, Chip, ErrorState, Loading, LogoHeader, Notice,
  Screen, TextField, ToggleRow,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { colors, radius, typography } from '../theme';
import { formatDate } from '../utils/format';
import {
  inviteRoleLabel, parseFamilyInviteToken,
} from '../utils/inviteLink';
import { shareOrCopy } from '../utils/share';

/** Post-auth onboarding wizard (join-family batch). The server
 * state decides the step: name -> context confirmation -> program
 * -> family group. Every mutating call returns full state, so the
 * screen simply renders next_step. Joining a program is
 * required (no skip); family setup may skip and resume later.
 * and never blocks Home; incomplete setup reprompts on launch. */

const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, v));

const errText = (e: unknown, fallback: string) =>
  (e instanceof Error && e.message ? e.message : fallback);

/** Server codes are for developers, never for the screen. Map
 * known codes to plain words; humanize anything else so a raw
 * snake_case string can never reach a volunteer. */
const humanLabel = (code?: string) => {
  if (!code) return undefined;
  const known: Record<string, string> = {
    same_last_name: 'Shares your last name',
    needs_family: 'Needs a family',
    needs_host: 'Needs a host',
    needs_delivery: 'Needs delivery',
    confirmed: 'Confirmed',
    assigned: 'Confirmed',
    completed: 'Completed',
    cancelled: 'Cancelled',
    canceled: 'Cancelled',
    pending: 'Waiting',
    open: 'Open',
  };
  const words = known[code] ?? code.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};

/** Profile-pic bubbles: photo when set, initial otherwise. Sizes
 * derive from the available width (relative sizing, clamped). */
export function MemberBubbles({ members, label }: {
  members: MemberBubble[]; label: string;
}) {
  const { width } = useWindowDimensions();
  const size = clamp(width * 0.11, 36, 52);
  if (!members.length) return null;
  const names = members.map((m) =>
    `${m.first_name}${m.is_you ? ' (you)' : ''}`).join(', ');
  return (
    <View accessible accessibilityLabel={`${label}: ${names}`}
      style={{ flexDirection: 'row', flexWrap: 'wrap',
        alignItems: 'center', gap: size * 0.18 }}>
      {members.map((member, i) => (
        <View key={`${member.first_name}-${i}`}
          style={{ alignItems: 'center', gap: 2,
            width: size * 1.35 }}>
          {member.avatar_url ? (
            <Image source={{ uri: member.avatar_url }}
              accessibilityElementsHidden
              importantForAccessibility="no-hide-descendants"
              style={{ width: size, height: size,
                borderRadius: size / 2,
                backgroundColor: colors.purpleTint }} />
          ) : (
            <View accessibilityElementsHidden
              importantForAccessibility="no-hide-descendants"
              style={{ width: size, height: size,
                borderRadius: size / 2, alignItems: 'center',
                justifyContent: 'center',
                backgroundColor: colors.purpleTint }}>
              <Text style={[typography.bodyStrong,
                { color: colors.purple, fontSize: size * 0.42 }]}>
                {(member.first_name.trim()[0] ?? '?').toUpperCase()}
              </Text>
            </View>
          )}
          <Text numberOfLines={1} style={[typography.small,
            { textAlign: 'center' }]}>
            {member.first_name}{member.is_you ? ' (you)' : ''}
          </Text>
        </View>
      ))}
    </View>
  );
}

/** Annalakshmi program icon/logo: the program's own logo when the
 * API sends one, else the bundled Annalakshmi logo. */
export function ProgramMark({ program }: {
  program?: OnboardingProgram | null;
}) {
  const { width } = useWindowDimensions();
  const size = clamp(width * 0.24, 76, 128);
  const name = program?.brand_name ?? program?.name ?? 'Annalakshmi';
  return (
    <View style={{ alignItems: 'center', gap: 4 }}
      accessible accessibilityLabel={name}>
      <Image
        source={program?.logo_url
          ? { uri: program.logo_url }
          : require('../../assets/annalakshmi-logo.png')}
        resizeMode="contain"
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
        style={{ width: size, height: size,
          borderRadius: radius.md }} />
      <Text style={[typography.heading, { textAlign: 'center' }]}>
        {name}
      </Text>
      {program?.tagline ? (
        <Text style={[typography.small, { textAlign: 'center' }]}>
          {program.tagline}
        </Text>
      ) : null}
    </View>
  );
}

function OtherFamilyCard({ family, busy, onJoin, joinLabel }: {
  family: OtherFamily; busy: boolean;
  onJoin: (family: OtherFamily) => void; joinLabel?: string;
}) {
  return (
    <Card>
      <Text style={typography.heading}>{family.name}</Text>
      <MemberBubbles members={family.adult_members ?? []}
        label={`Adults in ${family.name}`} />
      {family.adult_first_names?.length ? (
        <Text style={typography.small}>
          Adults: {family.adult_first_names.join(', ')}
        </Text>
      ) : null}
      {humanLabel(family.match_reason) ? (
        <Text style={typography.small}>
          {humanLabel(family.match_reason)}
        </Text>
      ) : null}
      <Button
        title={family.already_requested
          ? 'Request already sent'
          : joinLabel ?? `Join ${family.name}`}
        disabled={busy || Boolean(family.already_requested)}
        loading={busy}
        onPress={() => onJoin(family)} />
    </Card>
  );
}

interface MemberRow {
  name: string; phone: string; isMinor: boolean;
}

export function OnboardingWizardScreen() {
  const {
    onboarding: state, applyOnboardingState, refreshOnboarding,
    refreshSession, finishOnboarding, deferOnboarding,
    pendingSignup, setPendingSignup,
    pendingInvite, setPendingInvite,
    pendingFamilyInvite, setPendingFamilyInvite,
  } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [firstName, setFirstName] = useState(
    state?.user.first_name
    ?? state?.user.name?.split(' ').slice(0, -1).join(' ') ?? '');
  const [lastName, setLastName] = useState(
    state?.user.last_name
    ?? state?.user.name?.split(' ').slice(-1)[0] ?? '');
  const [role, setRole] = useState<string | undefined>(
    pendingInvite?.role);
  const [pickerPrograms, setPickerPrograms] = useState<
    OnboardingProgram[] | undefined>();
  const [familyView, setFamilyView] = useState<
    'main' | 'search' | 'create' | 'invite'>('main');
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<
    OtherFamily[] | null>(null);
  const [suggestions, setSuggestions] = useState<OtherFamily[]>(
    state?.same_last_name_suggestions ?? []);
  const [familyName, setFamilyName] = useState('');
  const [memberRows, setMemberRows] = useState<MemberRow[]>([]);
  const [skipMembers, setSkipMembers] = useState(false);
  const [promptExisting, setPromptExisting] = useState<
    OtherFamily | undefined>();
  const [inviteLink, setInviteLink] = useState('');

  const apply = (next: OnboardingState) => {
    applyOnboardingState(next);
    const detail = next.confirmation_result?.detail
      ?? next.confirmation_result?.message;
    if (detail) setNotice(detail);
    if (next.same_last_name_suggestions?.length) {
      setSuggestions(next.same_last_name_suggestions);
    }
    // Roles/family may have changed; reconcile the session (this
    // also refetches onboarding state, keeping server truth).
    void refreshSession();
  };

  const act = async (fn: () => Promise<OnboardingState>) => {
    setBusy(true); setError(undefined);
    try {
      apply(await fn());
      return true;
    } catch (e) {
      setError(errText(e, 'That did not go through. Please try again.'));
      return false;
    } finally { setBusy(false); }
  };

  // Invite/program context is preserved through OTP + name, then
  // submitted for confirmation. Joining waits for Confirm.
  const contextSignature = [
    pendingFamilyInvite?.token ?? '',
    pendingInvite?.token ?? '',
    pendingSignup.programSlug ?? '',
  ].join('|');
  const contextSent = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!state || state.needs_name || busy) return;
    if (contextSent.current === contextSignature) return;
    const body = pendingFamilyInvite?.token
      ? { family_invite_token: pendingFamilyInvite.token }
      : pendingInvite?.token
        ? { signup_invite_token: pendingInvite.token,
            ...(pendingInvite.role ? { role: pendingInvite.role } : {}) }
        : pendingSignup.programSlug
          && (state.needs_program || state.needs_family_setup)
          ? { program_slug: pendingSignup.programSlug }
          : undefined;
    if (!body) return;
    contextSent.current = contextSignature;
    void (async () => {
      const ok = await act(() => api.onboardingContext(body));
      if (ok) {
        if ('family_invite_token' in body) setPendingFamilyInvite(null);
        if ('signup_invite_token' in body) setPendingInvite(null);
        if ('program_slug' in body) setPendingSignup({});
      } else {
        contextSent.current = undefined;
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.needs_name, contextSignature, busy]);

  // Single program auto-assigns; the picker appears only when
  // there is a real choice (multi-program or 400 program_required).
  const autoAttempted = useRef(false);
  useEffect(() => {
    if (!state || state.next_step !== 'program' || busy
      || autoAttempted.current) return;
    const available = state.available_programs ?? [];
    const auto = state.program_auto_assign?.available
      || available.length <= 1;
    if (!auto) { setPickerPrograms(available); return; }
    autoAttempted.current = true;
    void (async () => {
      setBusy(true); setError(undefined);
      try {
        apply(await api.onboardingProgram());
      } catch (e) {
        if (e instanceof ApiError && e.code === 'program_required') {
          const body = (e.body ?? {}) as {
            available_programs?: OnboardingProgram[];
          };
          setPickerPrograms(body.available_programs ?? available);
        } else {
          setError(errText(e,
            'We could not join the program automatically.'));
          setPickerPrograms(available);
        }
      } finally { setBusy(false); }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.next_step, busy]);

  // Same-last-name suggestions, enriched with match reason.
  useEffect(() => {
    if (state?.next_step !== 'family') return;
    let live = true;
    api.onboardingFamilySuggestions()
      .then((r) => { if (live && r.results?.length) setSuggestions(r.results); })
      .catch(() => { /* state suggestions already shown */ });
    return () => { live = false; };
  }, [state?.next_step]);

  if (!state) {
    return (
      <Screen>
        <LogoHeader compact />
        <Loading />
        <Button title="Try again" variant="secondary"
          onPress={() => void refreshOnboarding()} />
      </Screen>
    );
  }

  const joinExisting = async (family: OtherFamily) => {
    setBusy(true); setError(undefined);
    try {
      await api.requestJoinFamily({ family_id: family.id });
      setNotice(`Asked ${family.name}. An adult in the family `
        + 'group can approve on WhatsApp or in the app.');
      const next = await refreshOnboarding();
      if (next) apply(next);
      await refreshSession();
    } catch (e) {
      setError(errText(e, 'That request did not go through.'));
    } finally { setBusy(false); }
  };

  const header = (
    <>
      <LogoHeader compact />
      {error ? <Notice message={error} tone="error" /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
    </>
  );
  // Screens that show the program mark already carry the logo;
  // repeating LogoHeader above it showed the logo twice.
  const notices = (
    <>
      {error ? <Notice message={error} tone="error" /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
    </>
  );

  if (state.next_step === 'name' || state.needs_name) {
    return (
      <Screen>
        {header}
        <Text style={typography.title}>Your name</Text>
        <Text style={typography.body}>
          So your family group and thank-you posts use your real name.
        </Text>
        <TextField required label="First name" value={firstName}
          onChangeText={setFirstName} autoComplete="given-name"
          textContentType="givenName" />
        <TextField required label="Last name" value={lastName}
          onChangeText={setLastName} autoComplete="family-name"
          textContentType="familyName" />
        <Button title="Continue" loading={busy}
          disabled={!firstName.trim() || !lastName.trim()}
          onPress={() => void act(() => api.onboardingName(
            firstName.trim(), lastName.trim()))} />
      </Screen>
    );
  }

  const confirmation = state.confirmation;
  if (state.next_step === 'confirm_context'
    || confirmation?.required) {
    const signup = confirmation?.signup;
    const openRoles = signup?.open_roles ?? [];
    const chosenRole = role ?? confirmation?.role
      ?? (openRoles.length === 1 ? openRoles[0] : undefined);
    return (
      <Screen>
        {notices}
        <ProgramMark program={confirmation?.program
          ?? state.programs_joined[0]} />
        <Text style={[typography.title, { textAlign: 'center' }]}>
          Is this you?
        </Text>
        {confirmation?.family ? (
          <Card>
            <Text style={typography.heading}>
              {confirmation.family.name}
            </Text>
            <MemberBubbles members={confirmation.family.members ?? []}
              label={`Members of ${confirmation.family.name}`} />
          </Card>
        ) : null}
        {signup ? (
          <Card>
            <Text style={typography.heading}>
              Signup · {formatDate(signup.date)}
            </Text>
            {(signup.shelters ?? []).map((shelter, i) => (
              <Text key={i} style={typography.body}>
                {typeof shelter === 'string' ? shelter : shelter.name}
                {typeof shelter !== 'string' && shelter.meals_needed
                  ? ` · ${shelter.meals_needed} meals` : ''}
              </Text>
            ))}
            {signup.host_family_name ? (
              <Text style={typography.small}>
                Hosted by {signup.host_family_name}
              </Text>
            ) : null}
            {signup.status ? (
              <Text style={typography.small}>
                Status: {humanLabel(signup.status)}
              </Text>
            ) : null}
            {openRoles.length > 1 ? (
              <>
                <Text style={typography.bodyStrong}>Pick your role</Text>
                <View style={{ flexDirection: 'row',
                  flexWrap: 'wrap', gap: 8 }}>
                  {openRoles.map((open) => (
                    <Chip key={open} label={inviteRoleLabel(open)}
                      selected={chosenRole === open}
                      onPress={() => setRole(open)} />
                  ))}
                </View>
              </>
            ) : chosenRole ? (
              <Text style={typography.body}>
                Role: {inviteRoleLabel(chosenRole)}
              </Text>
            ) : null}
          </Card>
        ) : null}
        {confirmation?.expires_at ? (
          <Text style={typography.small}>
            This invite expires {formatDate(
              confirmation.expires_at.slice(0, 10))}.
          </Text>
        ) : null}
        <Button title="Confirm" loading={busy}
          disabled={Boolean(signup) && openRoles.length > 1
            && !chosenRole}
          onPress={() => void (async () => {
            const ok = await act(
              () => api.onboardingConfirm(chosenRole ?? undefined));
            if (ok) {
              setPendingInvite(null);
              setPendingFamilyInvite(null);
              setPendingSignup({});
            }
          })()} />
        <Button title="Not now" variant="ghost" disabled={busy}
          onPress={deferOnboarding} />
        <Text style={typography.small}>
          Nothing joins until you confirm. We will ask again next
          time you open the app.
        </Text>
      </Screen>
    );
  }

  if (state.next_step === 'program' || state.needs_program) {
    const programs = pickerPrograms ?? state.available_programs ?? [];
    return (
      <Screen>
        {notices}
        <Text style={typography.title}>Join Annalakshmi</Text>
        {busy || !programs.length ? (
          <>
            <Loading />
            <Text style={typography.body}>
              Joining your Annalakshmi program…
            </Text>
          </>
        ) : (
          programs.map((program) => (
            <Card key={String(program.id)}>
              <ProgramMark program={program} />
              {[program.city, program.region].filter(Boolean).length ? (
                <Text style={[typography.small,
                  { textAlign: 'center' }]}>
                  {[program.city, program.region]
                    .filter(Boolean).join(', ')}
                </Text>
              ) : null}
              {program.requires_organizer_invite ? (
                <Text style={[typography.body, { textAlign: 'center' }]}>
                  This program is invite-only. Ask an organizer to
                  invite your number, then open that invite link.
                </Text>
              ) : (
                <Button
                  title={`Join ${program.brand_name ?? program.name}`}
                  loading={busy}
                  onPress={() => void act(
                    () => api.onboardingProgram(program.slug))} />
              )}
            </Card>
          ))
        )}
        {error ? (
          <Button title="Try again" variant="secondary" disabled={busy}
            onPress={() => {
              autoAttempted.current = false;
              setPickerPrograms(undefined);
              void refreshOnboarding();
            }} />
        ) : null}
        <Text style={typography.small}>
          Joining a program is required to continue. Family setup
          can be skipped later.
        </Text>
      </Screen>
    );
  }

  if (state.next_step === 'family_join_pending'
    || state.pending_join_request) {
    const pending = state.pending_join_request;
    const familyNamePending = pending?.family?.name
      ?? pending?.family_name ?? 'your family group';
    return (
      <Screen>
        {notices}
        <ProgramMark program={state.programs_joined[0]} />
        <Text style={typography.title}>Waiting for an answer</Text>
        <Card>
          <Text style={typography.body}>
            You asked to join {familyNamePending}. An adult in the
            family group can approve on WhatsApp or in the app.
            Nothing changes until they answer.
          </Text>
          {pending?.expires_at ? (
            <Text style={typography.small}>
              This request expires {formatDate(
                pending.expires_at.slice(0, 10))}.
            </Text>
          ) : null}
        </Card>
        <Button title="Check again" loading={busy}
          onPress={() => void (async () => {
            setBusy(true);
            try {
              const next = await refreshOnboarding();
              if (next) apply(next);
            } finally { setBusy(false); }
          })()} />
        <Button title="Continue to Home" variant="secondary"
          disabled={busy} onPress={deferOnboarding} />
        {pending?.id ? (
          <Button title="Withdraw request" variant="ghost"
            disabled={busy}
            onPress={() => void (async () => {
              setBusy(true); setError(undefined);
              try {
                await api.withdrawFamilyJoinRequest(pending.id!);
                const next = await refreshOnboarding();
                if (next) apply(next);
              } catch (e) {
                setError(errText(e, 'Could not withdraw that request.'));
              } finally { setBusy(false); }
            })()} />
        ) : null}
      </Screen>
    );
  }

  if (state.next_step === 'family' || state.needs_family_setup) {
    const lastNameValue = state.user.last_name ?? lastName;
    if (familyView === 'search') {
      return (
        <Screen>
          {header}
          <Text style={typography.title}>
            Join an existing family group
          </Text>
          <Text style={typography.body}>
            Search by family name. We show adult first names only,
            never phone numbers or children.
          </Text>
          <TextField label="Family name" value={searchQuery}
            onChangeText={setSearchQuery} placeholder="e.g. Sharma"
            autoCapitalize="words" returnKeyType="search" />
          <Button title="Search" loading={busy}
            disabled={searchQuery.trim().length < 3}
            onPress={() => void (async () => {
              setBusy(true); setError(undefined);
              try {
                const r = await api.onboardingFamilySearch(
                  searchQuery.trim());
                setSearchResults(r.results ?? []);
              } catch (e) {
                setError(errText(e, 'Search did not go through.'));
              } finally { setBusy(false); }
            })()} />
          {searchQuery.trim().length > 0
            && searchQuery.trim().length < 3 ? (
              <Text style={typography.small}>
                Type at least 3 letters.
              </Text>
            ) : null}
          {searchResults !== null && !searchResults.length ? (
            <Notice message={'No family group found with that name. '
              + 'Check the spelling, or create a new family group.'} />
          ) : null}
          {(searchResults ?? []).map((family) => (
            <OtherFamilyCard key={String(family.id)} family={family}
              busy={busy} onJoin={(f) => void joinExisting(f)} />
          ))}
          <Button title="Back" variant="ghost" disabled={busy}
            onPress={() => setFamilyView('main')} />
        </Screen>
      );
    }
    if (familyView === 'invite') {
      return (
        <Screen>
          {header}
          <Text style={typography.title}>I have an invite link</Text>
          <Text style={typography.body}>
            Paste the family invite link you received. You will
            confirm before joining.
          </Text>
          <TextField label="Invite link" value={inviteLink}
            onChangeText={setInviteLink} autoCapitalize="none"
            autoCorrect={false}
            placeholder="annalakshmi://invite/family/…" />
          <Button title="Continue" loading={busy}
            disabled={!inviteLink.trim()}
            onPress={() => void (async () => {
              const token = parseFamilyInviteToken(inviteLink.trim());
              if (!token) {
                setError('That does not look like a family invite link.');
                return;
              }
              const ok = await act(() => api.onboardingContext(
                { family_invite_token: token }));
              if (ok) setFamilyView('main');
            })()} />
          <Button title="Back" variant="ghost" disabled={busy}
            onPress={() => setFamilyView('main')} />
        </Screen>
      );
    }
    if (familyView === 'create') {
      const defaultName = lastNameValue
        ? `${lastNameValue} family` : '';
      return (
        <Screen>
          {header}
          <Text style={typography.title}>
            Create a new family group
          </Text>
          {promptExisting ? (
            <Card accent="gold">
              <Text style={typography.heading}>
                This family group may already exist
              </Text>
              <Text style={typography.body}>
                {promptExisting.name} is already here. Joining it
                keeps your service together in one family group.
              </Text>
              <MemberBubbles
                members={promptExisting.adult_members ?? []}
                label={`Adults in ${promptExisting.name}`} />
              <Button title={`Join ${promptExisting.name}`}
                loading={busy}
                onPress={() => void joinExisting(promptExisting)} />
              <Button title="Use a different family name"
                variant="ghost" disabled={busy}
                onPress={() => setPromptExisting(undefined)} />
            </Card>
          ) : null}
          <TextField label="Family group name"
            value={familyName || defaultName}
            onChangeText={setFamilyName}
            placeholder="e.g. Sharma family" />
          <Text style={typography.body}>
            Adding family members is optional. Adults verify their
            own number; children under 18 are kept private and
            never asked for a phone number.
          </Text>
          <ToggleRow label="Skip members for now"
            description="On: create the group with just you. You can add members later from Profile."
            value={skipMembers} onChange={setSkipMembers} />
          {!skipMembers ? (
            <>
              {memberRows.map((row, i) => (
                <Card key={i}>
                  <TextField label={`Member ${i + 1} name`}
                    value={row.name}
                    onChangeText={(v) => setMemberRows((rows) =>
                      rows.map((r, j) => (j === i
                        ? { ...r, name: v } : r)))} />
                  <ToggleRow label="Child under 18"
                    value={row.isMinor}
                    onChange={(v) => setMemberRows((rows) =>
                      rows.map((r, j) => (j === i
                        ? { ...r, isMinor: v, phone: v ? '' : r.phone }
                        : r)))} />
                  {!row.isMinor ? (
                    <TextField label="Their mobile number (optional)"
                      value={row.phone} keyboardType="phone-pad"
                      onChangeText={(v) => setMemberRows((rows) =>
                        rows.map((r, j) => (j === i
                          ? { ...r, phone: v } : r)))} />
                  ) : null}
                  <Button title={`Remove member ${i + 1}`}
                    variant="ghost" disabled={busy}
                    onPress={() => setMemberRows((rows) =>
                      rows.filter((_, j) => j !== i))} />
                </Card>
              ))}
              <Button title="Add a family member" variant="secondary"
                disabled={busy}
                onPress={() => setMemberRows((rows) => [...rows,
                  { name: '', phone: '', isMinor: false }])} />
            </>
          ) : null}
          <Button title="Create a new family group" loading={busy}
            onPress={() => void (async () => {
              const name = (familyName || defaultName).trim();
              const members = skipMembers ? [] : memberRows
                .filter((r) => r.name.trim())
                .map((r) => ({
                  name: r.name.trim(),
                  ...(r.phone.trim() && !r.isMinor
                    ? { phone: r.phone.trim() } : {}),
                  ...(r.isMinor ? { is_minor: true } : {}),
                }));
              setBusy(true); setError(undefined);
              try {
                apply(await api.onboardingCreateFamilyGroup({
                  ...(name && name !== defaultName
                    ? { family_name: name }
                    : lastNameValue ? { last_name: lastNameValue }
                    : { family_name: name }),
                  ...(skipMembers
                    ? { skip_members: true }
                    : members.length ? { members } : {}),
                }));
              } catch (e) {
                if (e instanceof ApiError
                  && e.code === 'prompt_join_existing') {
                  const body = (e.body ?? {}) as {
                    existing_family?: OtherFamily;
                  };
                  if (body.existing_family) {
                    setPromptExisting(body.existing_family);
                  } else {
                    setError(errText(e,
                      'This family group may already exist.'));
                  }
                } else {
                  setError(errText(e,
                    'That did not go through. Please try again.'));
                }
              } finally { setBusy(false); }
            })()} />
          <Button title="Back" variant="ghost" disabled={busy}
            onPress={() => setFamilyView('main')} />
        </Screen>
      );
    }
    return (
      <Screen>
        {notices}
        <ProgramMark program={state.programs_joined[0]} />
        <Text style={typography.title}>Your family group</Text>
        <Text style={typography.body}>
          Your family serves together as one unit. If one of these
          is your family, join it so your service stays together.
        </Text>
        {suggestions.length ? (
          <>
            <Text style={typography.heading}>
              Family groups with your last name
            </Text>
            {suggestions.map((family) => (
              <OtherFamilyCard key={String(family.id)} family={family}
                busy={busy} onJoin={(f) => void joinExisting(f)} />
            ))}
          </>
        ) : null}
        <Text style={typography.body}>
          {suggestions.length
            ? 'If you do not recognise these families, you can '
              + 'search for other families, or continue and add '
              + 'your family members now.'
            : 'If your family is already here, search for it. '
              + 'Otherwise, continue and add your family members '
              + 'now.'}
        </Text>
        <Button title="Search for other families"
          variant="secondary" disabled={busy}
          onPress={() => setFamilyView('search')} />
        <Button title="Continue and add my family members"
          disabled={busy}
          onPress={() => setFamilyView('create')} />
        <Button title="I have an invite link" variant="ghost"
          disabled={busy} onPress={() => setFamilyView('invite')} />
        <Button title="Skip for now" variant="ghost" loading={busy}
          onPress={() => void act(() => api.onboardingFamilySkip())} />
        <Text style={typography.small}>
          Skipping creates a family group with just you, so you can
          serve right away. Finish setup any time from Home or
          Profile.
        </Text>
      </Screen>
    );
  }

  // done / complete / skipped with nothing blocking
  return (
    <Screen>
      {notices}
      <ProgramMark program={state.programs_joined[0]} />
      <Text style={[typography.title, { textAlign: 'center' }]}>
        You are all set
      </Text>
      {state.family ? (
        <Card>
          <Text style={typography.heading}>{state.family.name}</Text>
          <MemberBubbles members={state.family.members ?? []}
            label={`Members of ${state.family.name}`} />
        </Card>
      ) : null}
      <Button title="Continue to Home" loading={busy}
        onPress={() => { finishOnboarding(); }} />
    </Screen>
  );
}

/** Home alert + Profile resume entry for skipped/incomplete
 * setup. Renders nothing when setup is complete. */
export function OnboardingResumeCard() {
  const { onboarding, resumeOnboardingWizard } = useAuth();
  if (!onboarding || onboarding.is_complete) return null;
  if (!onboarding.home_alert && !onboarding.skipped_steps.length
    && !onboarding.resumable_steps.length
    && !onboarding.pending_join_request) return null;
  const remaining = onboarding.resumable_steps.length
    ? onboarding.resumable_steps
    : onboarding.skipped_steps;
  const label = (step: string) => step === 'family'
    ? 'join or create your family group'
    : step === 'program' ? 'join your Annalakshmi program'
    : step === 'name' ? 'add your name'
    : step.replace(/_/g, ' ');
  return (
    <Card accent="gold">
      <Text style={typography.heading}>Finish setting up</Text>
      <Text style={typography.body}>
        {onboarding.pending_join_request
          ? 'Your request to join a family group is waiting for '
            + 'an answer.'
          : remaining.length
            ? `Still to do: ${remaining.map(label).join(', then ')}.`
            : 'A setup step is still waiting for you.'}
      </Text>
      <Button title="Finish setting up"
        onPress={resumeOnboardingWizard} />
    </Card>
  );
}

/** Adult member invites someone into their own family group.
 * The link joins directly after sign-in + confirmation; no
 * approval step. Callers gate this to adult members. */
export function FamilyInviteShareCard() {
  const [invitedName, setInvitedName] = useState('');
  const [invitedPhone, setInvitedPhone] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [link, setLink] = useState<string | undefined>();
  return (
    <Card>
      <Text style={typography.heading}>
        Invite a family member
      </Text>
      <Text style={typography.small}>
        Share a link that joins them to your family group after
        they sign in with a WhatsApp code and confirm. The link
        expires in 1 year and works once.
      </Text>
      <TextField label="Their name (optional)" value={invitedName}
        onChangeText={setInvitedName} />
      <TextField label="Their mobile number (optional)"
        value={invitedPhone} onChangeText={setInvitedPhone}
        keyboardType="phone-pad" />
      <Button title="Create and share invite link" loading={busy}
        onPress={() => void (async () => {
          setBusy(true); setError(undefined); setNotice(undefined);
          try {
            const invite = await api.createFamilyInvite({
              ...(invitedName.trim()
                ? { invited_name: invitedName.trim() } : {}),
              ...(invitedPhone.trim()
                ? { invited_phone: invitedPhone.trim() } : {}),
            });
            const message = [
              'Join our family group on Annalakshmi:',
              invite.url,
              invite.deep_link ? `In the app: ${invite.deep_link}` : '',
            ].filter(Boolean).join('\n');
            setLink(invite.url);
            const outcome = await shareOrCopy(message);
            setNotice(outcome === 'shared'
              ? `Invite link shared. It expires ${formatDate(
                  invite.expires_at.slice(0, 10))}.`
              : outcome === 'copied'
                ? `Invite link copied. It expires ${formatDate(
                    invite.expires_at.slice(0, 10))}.`
                : 'Invite link created below. Copy and share it.');
          } catch (e) {
            setError(errText(e, 'Could not create an invite link.'));
          } finally { setBusy(false); }
        })()} />
      {link ? (
        <Text selectable style={typography.small}
          accessibilityLabel={`Family invite link: ${link}`}>
          {link}
        </Text>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Card>
  );
}

interface LandingNav {
  navigate: (name: string, params?: object) => void;
  goBack: () => void;
  canGoBack: () => boolean;
}

/** Public family invite landing (web /invite/family/<token> and
 * annalakshmi://invite/family/<token>). Shows program + family
 * bubbles only; the token is kept through sign-in and the name
 * step, then confirmed in the wizard before joining. */
export function FamilyInviteLandingScreen(
  { route }: { route: { params?: { token?: string } } },
) {
  const navigation = useNavigation<LandingNav>();
  const {
    user, pendingFamilyInvite, setPendingFamilyInvite,
    resumeOnboardingWizard,
  } = useAuth();
  const token = route.params?.token ?? pendingFamilyInvite?.token ?? '';
  const landing = useAsync(
    () => api.onboardingInviteLanding(token), [token]);
  const data = landing.data;

  const leave = () => {
    setPendingFamilyInvite(null);
    if (navigation.canGoBack()) navigation.goBack();
    else navigation.navigate(user ? 'Tabs' : 'SignIn');
  };
  const accept = () => {
    setPendingFamilyInvite({ token });
    if (user) resumeOnboardingWizard();
    else navigation.navigate('SignIn');
  };

  return (
    <Screen>
      {landing.loading ? <><LogoHeader compact /><Loading /></>
        : landing.error || !data ? (
          <ErrorState
            message={landing.error
              ?? 'This invite link is not valid.'}
            onRetry={landing.reload} />
        ) : (
          <>
            <ProgramMark program={data.program} />
            <Text style={[typography.title, { textAlign: 'center' }]}>
              Join this family group
            </Text>
            {data.family ? (
              <Card>
                <Text style={typography.heading}>{data.family.name}</Text>
                <MemberBubbles
                  members={data.family.adult_members
                    ?? data.family.members ?? []}
                  label={`Adults in ${data.family.name}`} />
              </Card>
            ) : null}
            {data.invited_name ? (
              <Text style={typography.body}>
                Invited: {data.invited_name}
              </Text>
            ) : null}
            {data.expires_at ? (
              <Text style={typography.small}>
                This invite expires {formatDate(
                  data.expires_at.slice(0, 10))}.
              </Text>
            ) : null}
            {data.status && data.status !== 'active' ? (
              <>
                <Notice tone="error" message={
                  'This invite link is no longer active. Please '
                  + 'ask your family member for a new link.'} />
                <Button title="Continue" onPress={leave} />
              </>
            ) : (
              <>
                <Button
                  title={user
                    ? 'Continue'
                    : 'Continue with WhatsApp code'}
                  onPress={accept} />
                {!user ? (
                  <Text style={typography.small}>
                    Sign in with a WhatsApp code, add your name,
                    and confirm before you join. Nothing joins
                    until you confirm.
                  </Text>
                ) : null}
                <Button title="Not now" variant="ghost"
                  onPress={leave} />
              </>
            )}
          </>
        )}
    </Screen>
  );
}
