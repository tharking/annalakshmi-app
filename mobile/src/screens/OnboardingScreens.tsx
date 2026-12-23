import React, { useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { api, ApiError } from '../api/client';
import type { FamilyMember } from '../api/types';
import {
  Button, Card, Chip, confirmAction, LogoHeader, Notice, Screen,
  TextField, ToggleRow,
} from '../components/ui';
import { FALLBACK_SHELTERS } from '../data/shelters';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { OnboardingScreenProps } from '../navigation/types';
import { colors, typography } from '../theme';

/** Load shelters for Annalakshmi (or the signup-link group) from the
 * API; fall back to the labelled starting list offline. */
export function useShelters(programSlug?: string) {
  const { currentProgram, pendingSignup } = useAuth();
  const slug = programSlug ?? pendingSignup.programSlug ?? currentProgram?.slug;
  const { data, error, loading, reload } = useAsync(
    () => api.shelters(slug), [slug]);
  const fallback = slug && slug !== 'sewa-annalakshmi' ? [] : FALLBACK_SHELTERS;
  // Only claim the labelled offline list when it is actually shown;
  // other groups surface the server error instead of fake shelters.
  const offline = fallback.length > 0
    && (Boolean(error) || (data !== undefined && data.length === 0));
  return {
    shelters: offline ? fallback : (data ?? []), offline, loading, reload,
    error: offline ? undefined : error,
  };
}

/** Split an API error into per-field messages (shown under each
 * field) plus one plain summary. Backend messages are already
 * written for people; raw field names never reach the screen. */
function fieldErrorsFrom(e: unknown): {
  fields: Record<string, string>; general?: string;
} {
  if (e instanceof ApiError && e.body && typeof e.body === 'object') {
    const fields: Record<string, string> = {};
    let general: string | undefined;
    for (const [key, value] of Object.entries(
      e.body as Record<string, unknown>)) {
      if (key === 'code') continue;
      const text = Array.isArray(value) ? String(value[0]) : String(value);
      if (key === 'detail' || key === 'non_field_errors') general = text;
      else fields[key] = text;
    }
    if (Object.keys(fields).length || general) return { fields, general };
  }
  return {
    fields: {},
    general: e instanceof Error ? e.message : 'That did not go through. Please try again.',
  };
}

export function FamilyRegistrationScreen({ navigation, onFinish }: {
  navigation: OnboardingScreenProps<'FamilyRegistration'>['navigation'];
  /** Skip/finish signup without a shelter step; Home then prompts
   * the family to join a shelter. */
  onFinish?: () => void;
}) {
  const {
    pendingSignup, currentProgram, onboardingResume, hasFamily, user,
    recordOnboardingProgress,
  } = useAuth();
  const needsFamilyName = Boolean(
    user?.profile_setup_reasons?.includes('family_name'));
  // Names typed on JoinProgram before bridging here are kept.
  const [name, setName] = useState(pendingSignup.familyName ?? '');
  const [yourName, setYourName] = useState(pendingSignup.yourName ?? '');
  const [consent, setConsent] = useState({
    photo: false, social_tagging: false, birthday: false,
    contact_sharing: false,
  });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | undefined>();

  // Signup never asks for a shelter. A shelter-specific signup
  // link still joins that shelter; everyone else joins one later
  // from Home, Profile or My shelters.
  const linkShelterSlug = pendingSignup.shelterSlug
    ?? onboardingResume?.shelterSlug;

  const recorded = useRef(false);
  useEffect(() => {
    if (recorded.current) return;
    recorded.current = true;
    recordOnboardingProgress(hasFamily ? 'members' : 'family', {
      shelterSlug: linkShelterSlug,
      programSlug: pendingSignup.programSlug ?? currentProgram?.slug,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const save = async () => {
    if (saved) { navigation.navigate('AddMembers'); return; }
    if (!name.trim()
      || ['my family', 'family', 'unknown', 'me']
        .includes(name.trim().toLowerCase())) {
      setFields({ name: 'Please enter your real family name, so '
        + 'thank-you posts do not say My family.' });
      return;
    }
    setBusy(true); setError(undefined); setFields({});
    try {
      const family = await api.createFamily({
        name: name.trim(),
        ...(yourName.trim() ? { primary_name: yourName.trim() } : {}),
        // Signup links carry where they are joining: registering
        // joins that program, and that shelter when the link
        // names one. No link shelter: join one later from Home.
        ...((pendingSignup.programSlug ?? currentProgram?.slug)
          ? { program_slug: pendingSignup.programSlug ?? currentProgram?.slug }
          : {}),
        ...(linkShelterSlug ? { shelter_slug: linkShelterSlug } : {}),
      });
      recordOnboardingProgress('members',
        { shelterSlug: linkShelterSlug });
      // Permissions are for the person signing up, all off unless they
      // turn them on, and skippable: leaving them off is a full answer.
      if (Object.values(consent).some(Boolean)) {
        const me = family.members?.find((m) => m.is_primary)
          ?? family.members?.[0];
        if (me?.id) {
          try {
            await api.updateMemberConsents(me.id, consent);
          } catch {
            setSaved(true);
            setError('Your family is registered, but we could not save '
              + 'your permission choices. You can set them later in '
              + 'your profile.');
            return;
          }
        }
      }
      navigation.navigate('AddMembers');
    } catch (e) {
      const parsed = fieldErrorsFrom(e);
      setFields(parsed.fields);
      setError(parsed.general
        ?? 'Please check the highlighted fields and try again.');
    } finally { setBusy(false); }
  };

  if (hasFamily && !needsFamilyName && !saved) {
    return (
      <Screen>
        <LogoHeader compact />
        <Text style={typography.title}>Your family</Text>
        <Card>
          <Text style={typography.body}>
            Your family is already registered. Add family members
            if you like, then join a shelter from Home.
          </Text>
        </Card>
        <Button title="Continue setting up"
          onPress={() => navigation.navigate('AddMembers')} />
      </Screen>
    );
  }

  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Register your family</Text>
      <Text style={typography.body}>
        Your family serves together as one unit, about 2 to 3 Sundays a
        year. Adding family members is optional but recommended, so
        everyone can be thanked. Organizers
        never need a family profile.
      </Text>
      <Text style={typography.small}>
        {linkShelterSlug
          ? 'Your signup link is for one shelter, so your family '
            + 'joins that shelter. You can join or leave shelters '
            + 'any time from My shelters.'
          : 'No shelter to pick now. After signup, join a shelter '
            + 'from Home so Sundays there can be offered to your '
            + 'family.'}
      </Text>
      <TextField label="Family name" value={name} onChangeText={setName}
        placeholder="e.g. Sharma family" hint={fields.name} />
      <TextField label="Your name" value={yourName}
        onChangeText={setYourName} placeholder="e.g. Priya Sharma" />
      <Card>
        <Text style={typography.heading}>Your permissions (optional)</Text>
        <Text style={typography.body}>
          Skip this if you like — everything stays off, and you can
          change your mind any time in your profile. Choices here save
          when you tap Save below. Children under 18
          are always kept private and are never asked for these.
        </Text>
        <ToggleRow label="Use my photo in thank-you posts"
          value={consent.photo}
          onChange={(v) => setConsent((c) => ({ ...c, photo: v }))} />
        <ToggleRow label="Tag me in thank-you posts"
          description="We never collect Facebook or Instagram usernames; this only says we may tag you if you are already connected there."
          value={consent.social_tagging}
          onChange={(v) => setConsent((c) => ({ ...c, social_tagging: v }))} />
        <ToggleRow label="Send me birthday wishes"
          description="Month and day only, never the year."
          value={consent.birthday}
          onChange={(v) => setConsent((c) => ({ ...c, birthday: v }))} />
        <ToggleRow label="Share my phone number with my Sunday team"
          description="Only the family cooking or delivering with you that Sunday."
          value={consent.contact_sharing}
          onChange={(v) => setConsent((c) => ({ ...c, contact_sharing: v }))} />
      </Card>
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={saved ? 'Continue to family members'
        : 'Save and add family members'} onPress={save} loading={busy} />
      {!needsFamilyName ? (
        <Button title="Skip for now" variant="ghost" onPress={() => {
          // Straight to Home; joining a shelter happens there.
          if (onFinish) onFinish();
          else navigation.navigate('AddMembers');
        }} />
      ) : (
        <Text style={typography.small}>
          Add your family name to continue. Everything else can wait.
        </Text>
      )}
    </Screen>
  );
}

const EMPTY_MEMBER: FamilyMember = { name: '', relationship: '', phone: '', date_of_birth: '',
  is_minor_override: false };

const RELATIONSHIPS: { value: string; label: string }[] = [
  { value: 'spouse', label: 'Spouse' },
  { value: 'child', label: 'Child' },
  { value: 'parent', label: 'Parent' },
  { value: 'other', label: 'Other' },
];

/** Age from a YYYY-MM-DD date of birth, or undefined if not usable. */
function ageFromDob(dob?: string): number | undefined {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((dob ?? '').trim());
  if (!match) return undefined;
  const born = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  if (Number.isNaN(born.getTime())) return undefined;
  const now = new Date();
  let age = now.getFullYear() - born.getFullYear();
  if (now.getMonth() < born.getMonth()
    || (now.getMonth() === born.getMonth() && now.getDate() < born.getDate())) {
    age -= 1;
  }
  return age;
}

/** Reused in onboarding and from Profile. `onDone` decides where Done goes. */
export function AddMembersScreen({ onDone }: { onDone: () => void }) {
  const { hasAnyRole, onboardingResume, recordOnboardingProgress } = useAuth();
  // From Profile this is just editing; only onboarding (or finishing
  // an interrupted signup) records progress for the resume card.
  const inOnboarding = !hasAnyRole || onboardingResume !== null;
  const [member, setMember] = useState<FamilyMember>(EMPTY_MEMBER);
  const [added, setAdded] = useState<{ id?: string | number; name: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | undefined>();
  const [savedMsg, setSavedMsg] = useState<string | undefined>();
  const set = (patch: Partial<FamilyMember>) => { setSavedMsg(undefined); setMember((m) => ({ ...m, ...patch })); };


  const recorded = useRef(false);
  useEffect(() => {
    if (recorded.current || !inOnboarding) return;
    recorded.current = true;
    recordOnboardingProgress('members');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const age = ageFromDob(member.date_of_birth);
  const isChildUnder18 = Boolean(member.is_minor_override)
    || (age !== undefined && age < 18);

  const setChildUnder18 = (v: boolean) => set(v
    // Children under 18 are kept private: no phone or usernames.
    ? { is_minor_override: true, phone: '' }
    : { is_minor_override: false });

  const add = async (confirmMerge = false) => {
    const problems: Record<string, string> = {};
    if (!member.name.trim()) problems.name = 'Please enter their name.';
    if (!member.relationship) {
      problems.relationship = 'Choose how they are related to you.';
    }
    if (member.phone?.trim()
      && member.phone.replace(/\D/g, '').length < 7) {
      problems.phone = 'That phone number looks too short. Check it, '
        + 'or leave it blank — a phone number is optional.';
    }
    if (member.date_of_birth?.trim() && age === undefined) {
      problems.date_of_birth = 'Enter the date of birth as YYYY-MM-DD, '
        + 'or leave it blank and finish it later.';
    }
    if (Object.keys(problems).length) {
      setFields(problems);
      setError(Object.values(problems).join(' '));
      return;
    }
    setBusy(true); setError(undefined); setFields({});
    try {
      // Blank optional fields are omitted, phone included: a spouse or
      // child without a phone can always be added.
      const body: FamilyMember = {
        name: member.name.trim(),
        relationship: member.relationship,
        ...(member.phone?.trim() && !isChildUnder18
          ? { phone: member.phone.trim() } : {}),
        ...(member.date_of_birth?.trim()
          ? { date_of_birth: member.date_of_birth.trim() } : {}),
        ...(isChildUnder18 ? { is_minor_override: true } : {}),
        ...(confirmMerge ? { confirm_merge: true } : {}),
      };
      const saved = await api.addMember(body);
      setSavedMsg(saved.merged
        ? `${member.name.trim()} added — your families are now combined into one.`
        : saved.phone_stripped_for_minor
          ? `${member.name.trim()} added. Children under 18 are kept private, so no phone number was stored.`
          : `${member.name.trim()} added to your family.`);
      setAdded((a) => [...a, { id: saved.id, name: member.name.trim() }]);
      setMember(EMPTY_MEMBER);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'needs_merge_confirm'
          && !confirmMerge) {
        // Never merge silently: ask first, retry only on confirm.
        setBusy(false);
        const ok = await confirmAction(
          'Combine into one family?', e.message, 'Combine families');
        if (ok) await add(true);
        else setError('Not combined. Leave the number blank to add them without combining families.');
        return;
      }
      const parsed = fieldErrorsFrom(e);
      setFields(parsed.fields);
      setError(parsed.general
        ?? 'Please check the highlighted fields and try again.');
    } finally { setBusy(false); }
  };

  const done = () => {
    // Signup ends here — no shelter step. Home prompts the family
    // to join a shelter.
    onDone();
  };

  return (
    <Screen>
      <Text style={typography.title}>Family members</Text>
      <Text style={typography.body}>
        Optional but recommended, so everyone can be thanked. Date of
        birth can be finished later. We never collect Facebook or
        Instagram usernames.
        Adults verify their own phone number; children under 18 are
        kept private and their details are never shared publicly.
      </Text>
      {added.length ? (
        <Card>
          <Text style={typography.heading}>Added</Text>
          {added.map((n) => (
            <View key={String(n.id ?? n.name)} style={{ gap: 2 }}>
              <Text style={typography.body}>• {n.name}</Text>
              {n.id ? (
                <Button title={`Remove ${n.name}`} variant="danger"
                  disabled={busy}
                  onPress={async () => {
                    const ok = await confirmAction(
                      `Remove ${n.name}?`,
                      'They will be removed from your family. You can add them again later.',
                      'Remove');
                    if (!ok) return;
                    setBusy(true); setError(undefined);
                    try {
                      await api.removeMember(n.id!);
                      setAdded((a) => a.filter((x) => x.id !== n.id));
                      setSavedMsg(`${n.name} removed.`);
                    } catch (e) {
                      setError(fieldErrorsFrom(e).general
                        ?? `Could not remove ${n.name}.`);
                    } finally { setBusy(false); }
                  }} />
              ) : null}
            </View>
          ))}
        </Card>
      ) : null}
      <TextField label="Full name" value={member.name}
        onChangeText={(v) => set({ name: v })} hint={fields.name} />
      <View style={{ gap: 6 }}>
        <Text style={[typography.body, fields.relationship ? { color: colors.danger, fontWeight: '700' } : null]}>Relationship to you (required)</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {RELATIONSHIPS.map((r) => (
            <Chip key={r.value} label={r.label}
              selected={member.relationship === r.value}
              onPress={() => { set({ relationship: r.value }); setFields((f) => ({ ...f, relationship: '' })); setError(undefined); }} />
          ))}
        </View>
        {fields.relationship
          ? <Text style={[typography.body, { color: colors.danger, fontWeight: '600' }]}>{fields.relationship}</Text> : null}
      </View>
      <ToggleRow label="This member is a child under 18"
        value={isChildUnder18} onChange={setChildUnder18}
        description="Kept private: no public profile, no direct messages, no tagging in thank-you posts." />
      {isChildUnder18 ? (
        <Notice message={'For a child under 18 we only keep their name and, '
          + 'if you add it, their date of birth. No phone number or '
          + 'username is asked for or stored.'} />
      ) : (
        <>
          <TextField label="Their mobile number — also their WhatsApp (optional)"
            value={member.phone}
            onChangeText={(v) => set({ phone: v })} keyboardType="phone-pad"
            placeholder="+1 425 555 0123"
            hint={fields.phone
              ?? 'One number only: the mobile they use for WhatsApp. Leave blank if they do not have one; adults verify their own number with a WhatsApp code.'} />
        </>
      )}
      <TextField label="Date of birth (optional, finish later)" value={member.date_of_birth}
        onChangeText={(v) => set({ date_of_birth: v })} placeholder="YYYY-MM-DD"
        hint={fields.date_of_birth
          ?? 'Private. Used only for birthday wishes and keeping children under 18 private.'} />
      {error ? <Notice message={error} tone="error" /> : null}
      {savedMsg ? <Notice message={savedMsg} tone="success" /> : null}
      <Button title="Add this member" onPress={() => void add()} loading={busy} />
      <Button title={added.length ? 'Done' : 'Finish later'} variant="secondary" onPress={done} />
      {inOnboarding ? (
        <Text style={typography.small}>
          Next, Home will ask your family to join a shelter so
          Sundays there can be offered to you.
        </Text>
      ) : null}
    </Screen>
  );
}
