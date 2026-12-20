import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { api } from '../api/client';
import type { FamilyMember, Shelter } from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, LogoHeader, Notice,
  Screen, ShelterPicker, TextField, ToggleRow,
} from '../components/ui';
import { FALLBACK_SHELTERS } from '../data/shelters';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { OnboardingScreenProps } from '../navigation/types';
import { typography } from '../theme';
import { formatDate } from '../utils/format';

/** Load shelters for the current (or signup-link) program from the API;
 * fall back to the labelled starting list offline. */
export function useShelters(programSlug?: string) {
  const { currentProgram, pendingSignup } = useAuth();
  const slug = programSlug ?? pendingSignup.programSlug ?? currentProgram?.slug;
  const { data, error, loading, reload } = useAsync(
    () => api.shelters(slug), [slug]);
  const fallback = slug && slug !== 'sewa-annalakshmi' ? [] : FALLBACK_SHELTERS;
  // Only claim the labelled offline list when it is actually shown;
  // other programs surface the server error instead of fake shelters.
  const offline = fallback.length > 0
    && (Boolean(error) || (data !== undefined && data.length === 0));
  return {
    shelters: offline ? fallback : (data ?? []), offline, loading, reload,
    error: offline ? undefined : error,
  };
}

export function FamilyRegistrationScreen({ navigation }: OnboardingScreenProps<'FamilyRegistration'>) {
  const { pendingSignup, currentProgram } = useAuth();
  const { shelters, offline, loading } = useShelters();
  const [name, setName] = useState('');
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const save = async () => {
    if (!name.trim()) { setError('Please enter your family name.'); return; }
    setBusy(true); setError(undefined);
    try {
      // A fallback (negative id) shelter cannot be sent to the server yet;
      // the family picks/confirms the real shelter on the next screens.
      await api.createFamily({
        name: name.trim(),
        // Signup links carry the program: registering joins it directly.
        ...((pendingSignup.programSlug ?? currentProgram?.slug)
          ? { program_slug: pendingSignup.programSlug ?? currentProgram?.slug }
          : {}),
        ...(shelter && String(shelter.id).length > 2
          ? { preferred_shelter: shelter.id } : {}),
      });
      navigation.navigate('AddMembers');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save your family.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Register your family</Text>
      <Text style={typography.body}>
        Volunteering is per program, and your family serves as one unit,
        about 2 to 3 times a year. Registering family members is optional
        but recommended, so everyone gets recognised. Supervisor and
        coordinator roles never require a family profile.
      </Text>
      <TextField label="Family name" value={name} onChangeText={setName} placeholder="e.g. Sharma family" />
      {loading ? <Loading /> : (
        <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
      )}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Save and add family members" onPress={save} loading={busy} />
      <Button title="Skip for now" variant="ghost" onPress={() => navigation.navigate('ShelterPick')} />
    </Screen>
  );
}

const EMPTY_MEMBER: FamilyMember = { name: '', relationship: '', phone: '', date_of_birth: '',
  facebook_id: '', instagram_id: '', whatsapp_id: '', is_minor_override: false };

/** Reused in onboarding and from Profile. `onDone` decides where Done goes. */
export function AddMembersScreen({ onDone }: { onDone: () => void }) {
  const [member, setMember] = useState<FamilyMember>(EMPTY_MEMBER);
  const [added, setAdded] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const set = (patch: Partial<FamilyMember>) => setMember((m) => ({ ...m, ...patch }));
  const add = async () => {
    if (!member.name.trim()) { setError('Please enter the member name.'); return; }
    setBusy(true); setError(undefined);
    try {
      // Blank optional fields are omitted so "finish later" really is later.
      const body = Object.fromEntries(
        Object.entries(member).filter(([, v]) => v !== '' && v !== undefined)) as FamilyMember;
      await api.addMember(body);
      setAdded((a) => [...a, member.name.trim()]);
      setMember(EMPTY_MEMBER);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not add this member.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Family members</Text>
      <Text style={typography.body}>
        Optional but recommended. Date of birth and social IDs can be finished
        later. Adult members verify their own phone; minors are protected and
        their details are never shared publicly.
      </Text>
      {added.length ? <Card><Text style={typography.heading}>Added</Text>
        {added.map((n) => <Text key={n} style={typography.body}>• {n}</Text>)}</Card> : null}
      <TextField label="Full name" value={member.name} onChangeText={(v) => set({ name: v })} />
      <TextField label="Relationship" value={member.relationship} onChangeText={(v) => set({ relationship: v })}
        placeholder="e.g. Spouse, Daughter, Son" />
      <ToggleRow label="This member is a minor" value={Boolean(member.is_minor_override)}
        onChange={(v) => set({ is_minor_override: v })}
        description="Minors are protected: no public profile, no direct messages." />
      <TextField label="Mobile / WhatsApp number (optional)" value={member.phone}
        onChangeText={(v) => set({ phone: v })} keyboardType="phone-pad"
        hint="Adults verify their own number with a WhatsApp code." />
      <TextField label="Date of birth (optional, finish later)" value={member.date_of_birth}
        onChangeText={(v) => set({ date_of_birth: v })} placeholder="YYYY-MM-DD"
        hint="Private. Used only for age-appropriate recognition." />
      <TextField label="Facebook ID (optional, finish later)" value={member.facebook_id}
        onChangeText={(v) => set({ facebook_id: v })} autoCapitalize="none" />
      <TextField label="Instagram ID (optional, finish later)" value={member.instagram_id}
        onChangeText={(v) => set({ instagram_id: v })} autoCapitalize="none" />
      <TextField label="WhatsApp ID (optional, finish later)" value={member.whatsapp_id}
        onChangeText={(v) => set({ whatsapp_id: v })} autoCapitalize="none" />
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Add this member" onPress={add} loading={busy} />
      <Button title={added.length ? 'Done' : 'Finish later'} variant="secondary" onPress={onDone} />
    </Screen>
  );
}

export function ShelterPickScreen({ onFinish }: { onFinish: () => void }) {
  const { pendingSignup, currentProgram, refreshPrograms } = useAuth();
  const programSlug = pendingSignup.programSlug ?? currentProgram?.slug;
  const { shelters, offline, loading } = useShelters();
  const shifts = useAsync(() => api.shifts(programSlug), [programSlug]);
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const linked = shelters.find((sh) => sh.slug === pendingSignup.shelterSlug);
  const selected = shelter ?? linked;
  const [error, setError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const openShifts = (shifts.data ?? []).filter(
    (s) => !selected || String(s.shelter?.id) === String(selected.id) || s.shelter?.name === selected.name);
  const joinWaitlist = async () => {
    const shelter = selected;
    if (!shelter) { setError('Pick a shelter first.'); return; }
    if (Number(shelter.id) < 0) {
      setError('You appear to be offline. Reconnect to join the waitlist so we can record it.');
      return;
    }
    setBusy(true); setError(undefined);
    try {
      if (programSlug) await api.joinProgram(programSlug, shelter.slug);
      await api.joinWaitlist(shelter.id, programSlug);
      await refreshPrograms();
      setNotice(`You are on the waitlist for ${shelter.name}. We will offer dates on WhatsApp.`);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not join the waitlist.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Pick your shelter</Text>
      <Text style={typography.body}>
        Choose where your family would like to serve. If no shift fits in the
        next 3 months, join the waitlist or join a cooking party instead.
      </Text>
      {loading ? <Loading /> : (
        <ShelterPicker shelters={shelters} selectedId={selected?.id} onSelect={setShelter} offlineNote={offline} />
      )}
      {selected ? (
        <View style={{ gap: 8 }}>
          <Text style={typography.heading}>Upcoming shifts at {selected.name}</Text>
          {shifts.loading ? <Loading />
            : shifts.error ? <ErrorState message={shifts.error} onRetry={shifts.reload} />
            : openShifts.length === 0
              ? <EmptyState title="No open shifts shown"
                  message="Join the waitlist and we will offer your family a date on WhatsApp, with alternates." />
              : openShifts.slice(0, 5).map((s) => (
                  <Card key={String(s.id)}>
                    <Text style={typography.body}>{formatDate(s.date)}</Text>
                    {s.status ? <Chip label={s.status} /> : null}
                  </Card>))}
          <Button title={`Join waitlist for ${selected.name}`} variant="secondary"
            onPress={joinWaitlist} loading={busy} />
        </View>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Go to my home" onPress={onFinish} />
    </Screen>
  );
}
