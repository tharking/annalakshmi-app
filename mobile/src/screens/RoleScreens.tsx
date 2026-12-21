import React, { useEffect, useState } from 'react';
import { Platform, Pressable, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as DocumentPicker from 'expo-document-picker';
import * as FileSystem from 'expo-file-system';
import { api, ApiError } from '../api/client';
import type {
  Id, ImportConfirm, ImportPreview, RecordableOptInStatus, Shelter,
} from '../api/types';
import {
  BatchSummary, OPT_IN_HELP, OPT_IN_LABEL, OptInChips, schedulingModeOf,
  welcomeBatchText,
} from '../components/guardrails';
import {
  Button, Card, CheckboxRow, Chip, confirmAction, EmptyState, ErrorState,
  Loading, LogoHeader, Notice, Screen, TextField, ToggleRow,
} from '../components/ui';
import { roleSummary, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, looksLikePhone } from '../utils/format';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/**
 * Program-first entry: with several programs, choosing one is the first
 * step after login. Role(s) per program are shown because capabilities
 * follow the role in the selected program.
 */
export function ProgramSelectScreen() {
  const navigation = useNavigation();
  const { rolePrograms, currentProgram, setCurrentProgram, user, signOut } = useAuth();
  const choose = (slug: string) => {
    const program = rolePrograms.find((p) => p.slug === slug);
    if (!program) return;
    setCurrentProgram(program);
    if (navigation.canGoBack()) navigation.goBack();
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Choose a program</Text>
      <Text style={typography.body}>
        {user?.name ? `Namaste, ${user.name}. ` : ''}
        You have a role in more than one program. Pick the program to work
        in — your capabilities follow your role in that program, and you
        can switch any time.
      </Text>
      {rolePrograms.map((p) => (
        <Pressable key={p.slug} onPress={() => choose(p.slug)}
          accessibilityRole="button">
          <Card>
            <Text style={typography.heading}>
              {p.brand_name ?? p.name}{p.city ? ` · ${p.city}` : ''}
            </Text>
            {p.tagline ? <Text style={typography.small}>{p.tagline}</Text> : null}
            <Text style={typography.body}>Your role: {roleSummary(p)}</Text>
            {p.slug === currentProgram?.slug
              ? <Chip label="Last used" selected /> : null}
          </Card>
        </Pressable>
      ))}
      <Button title="Sign out" variant="ghost" onPress={() => void signOut()} />
    </Screen>
  );
}

/**
 * Join-program path: a signed-in user with no roles/memberships, or a
 * claimed volunteer joining another program. Supervisor/coordinator
 * users are never forced through family registration — this screen is
 * only for becoming a volunteer.
 */
export function JoinProgramScreen({ onFinish }: { onFinish?: () => void }) {
  const navigation = useNavigation();
  const {
    pendingSignup, currentProgram, hasFamily, refreshSession, signOut, user,
  } = useAuth();
  const [slug, setSlug] = useState(
    pendingSignup.programSlug ?? currentProgram?.slug ?? '');
  const [shelterSlug, setShelterSlug] = useState(pendingSignup.shelterSlug ?? '');
  const [familyName, setFamilyName] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const routeNames = navigation.getState()?.routeNames ?? [];
  const canRegisterFlow = routeNames.includes('FamilyRegistration');

  const join = async () => {
    const programSlug = slug.trim();
    if (!programSlug) { setError('Enter the program code from your signup link.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      if (!hasFamily) {
        if (!familyName.trim()) {
          setError('Enter your family name to register as a volunteer family.');
          setBusy(false);
          return;
        }
        await api.createFamily({ name: familyName.trim(), program_slug: programSlug });
      } else {
        await api.joinProgram(programSlug, shelterSlug.trim() || undefined);
      }
      await refreshSession();
      setNotice('You have joined this program as a volunteer family.');
      onFinish?.();
    } catch (e) { setError(errText(e, 'Could not join this program.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Join a program</Text>
      <Text style={typography.body}>
        {user?.phone ? `Signed in as ${user.phone}. ` : ''}
        Volunteering is per program: your family joins a program, then
        picks shelters inside it. If a supervisor added you by phone
        before, signing in with that number claims your existing
        volunteer record and history.
      </Text>
      <Card>
        <Text style={typography.heading}>Join as a volunteer family</Text>
        <TextField label="Program code (from your signup link)" value={slug}
          onChangeText={setSlug} autoCapitalize="none"
          placeholder="e.g. sewa-annalakshmi" />
        <TextField label="Shelter code (optional)" value={shelterSlug}
          onChangeText={setShelterSlug} autoCapitalize="none" />
        {!hasFamily ? (
          <TextField label="Family name" value={familyName}
            onChangeText={setFamilyName} placeholder="e.g. Sharma family"
            hint="Your family serves as one unit. Members can be added later." />
        ) : null}
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        <Button title={hasFamily ? 'Join this program' : 'Register family and join'}
          onPress={join} loading={busy} />
        {canRegisterFlow ? (
          <Button title="Register with members and pick a shelter" variant="secondary"
            onPress={() => (navigation as Nav).navigate(
              'FamilyRegistration' as never)} />
        ) : null}
      </Card>
      <Card>
        <Text style={typography.heading}>Expecting supervisor or coordinator access?</Text>
        <Text style={typography.small}>
          Those roles are appointed by a program supervisor or admin and
          need no family registration. If you were appointed, refresh —
          your program will appear with your role.
        </Text>
        <Button title="Refresh my programs" variant="secondary"
          onPress={() => void refreshSession()} />
      </Card>
      <Button title="Sign out" variant="ghost" onPress={() => void signOut()} />
    </Screen>
  );
}

/** Manage tab: supervisor sections for the whole program, coordinator
 * sections scoped to their own shelter(s). */
export function ManageHubScreen() {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, coordinatorShelterIds,
  } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const myShelters = (shelters.data ?? []).filter((s) => isSupervisor
    || coordinatorShelterIds.includes(String(s.id)));

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected" /></Screen>;
  }
  return (
    <Screen>
      <Text style={typography.title}>Manage</Text>
      <Text style={typography.body}>
        {currentProgram.brand_name ?? currentProgram.name} · {roleSummary(currentProgram)}
      </Text>
      {isSupervisor ? (
        <Card>
          <Text style={typography.heading}>Program Supervisor</Text>
          <Button title="Program roster (all shifts)" variant="secondary"
            onPress={() => navigation.navigate('Roster')} />
          <Button title="Volunteers (add, upload, edit)" variant="secondary"
            onPress={() => navigation.navigate('Volunteers')} />
          <Button title="Upload volunteers from CSV" variant="secondary"
            onPress={() => navigation.navigate('VolunteerImport')} />
          <Button title="Welcome trial batches (WhatsApp)" variant="secondary"
            onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
          <Button title="Duplicate-phone reviews" variant="secondary"
            onPress={() => navigation.navigate('DuplicateReviews')} />
          <Button title="Claimed volunteer records" variant="secondary"
            onPress={() => navigation.navigate('ClaimEvents')} />
          <Button title="Supervisors" variant="secondary"
            onPress={() => navigation.navigate('Supervisors')} />
          <Button title="Recognition approval queue" variant="secondary"
            onPress={() => navigation.navigate('RecognitionQueue')} />
          <Button title="Program settings" variant="secondary"
            onPress={() => navigation.navigate('ProgramSettings')} />
          <Button title="WhatsApp / Facebook / Instagram" variant="secondary"
            onPress={() => navigation.navigate('ChannelSettings')} />
          <Button title="Add a shelter" variant="secondary"
            onPress={() => navigation.navigate('ShelterEdit', {})} />
        </Card>
      ) : null}
      <Text style={typography.heading}>
        {isSupervisor ? 'Shelters' : 'Your shelter(s)'}
      </Text>
      {isCoordinator && !isSupervisor ? (
        <Text style={typography.small}>
          You coordinate {myShelters.length} shelter(s) in this program.
          Shift assignments, applications, volunteer mapping, menus and
          recognition approval for your shelter are under Manage shelter.
        </Text>
      ) : null}
      {shelters.loading ? <Loading />
        : shelters.error ? <ErrorState message={shelters.error} onRetry={shelters.reload} />
        : myShelters.length === 0
          ? <EmptyState title="No shelters to manage"
              message={isSupervisor
                ? 'Add the first shelter for this program.'
                : 'No shelter is assigned to you in this program yet. Ask the Program Supervisor.'} />
          : myShelters.map((s) => (
            <Card key={String(s.id)}>
              <Text style={typography.heading}>{s.name}</Text>
              <Text style={typography.small}>
                {[s.city, s.area].filter(Boolean).join(' · ')}
                {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
                {s.is_active === false ? ' · inactive' : ''}
              </Text>
              <Button title="Manage shelter" variant="secondary"
                onPress={() => navigation.navigate('ShelterManage',
                  { shelterId: s.id, shelterName: s.name })} />
              {isSupervisor ? (
                <>
                  <Button title="Edit shelter" variant="ghost"
                    onPress={() => navigation.navigate('ShelterEdit',
                      { shelterId: s.id })} />
                  <Button title="Coordinators" variant="ghost"
                    onPress={() => navigation.navigate('Coordinators',
                      { shelterId: s.id, shelterName: s.name })} />
                </>
              ) : null}
            </Card>))}
    </Screen>
  );
}

/** Supervisor: add/edit a shelter in the selected program. */
export function ShelterEditScreen({ route }: { route: { params?: { shelterId?: Id } } }) {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const shelterId = route.params?.shelterId;
  const existing = useAsync(
    () => (shelterId ? api.shelter(shelterId) : Promise.resolve(undefined)),
    [shelterId]);
  const [form, setForm] = useState({
    name: '', city: '', area: '', address: '', meals_needed: '',
    contact_name: '', contact_phone: '', notes: '', is_active: true,
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  useEffect(() => {
    const s = existing.data;
    if (s) {
      setForm({
        name: s.name ?? '', city: s.city ?? '', area: s.area ?? '',
        address: s.address ?? '',
        meals_needed: s.meals_needed ? String(s.meals_needed) : '',
        contact_name: s.contact_name ?? '', contact_phone: s.contact_phone ?? '',
        notes: s.notes ?? '', is_active: s.is_active !== false,
      });
    }
  }, [existing.data]);

  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = async () => {
    if (!form.name.trim()) { setError('Please enter the shelter name.'); return; }
    const meals = form.meals_needed.trim() ? Number(form.meals_needed) : undefined;
    if (meals !== undefined && (!Number.isFinite(meals) || meals < 0)) {
      setError('Meals needed must be a number.'); return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    const body: Partial<Shelter> = {
      name: form.name.trim(), city: form.city.trim(), area: form.area.trim(),
      address: form.address.trim(), meals_needed: meals,
      contact_name: form.contact_name.trim(),
      contact_phone: form.contact_phone.trim(), notes: form.notes.trim(),
      is_active: form.is_active,
    };
    try {
      if (shelterId) {
        await api.updateShelter(shelterId, body);
        setNotice(`${form.name.trim()} updated.`);
      } else {
        const shelter = await api.createShelter({
          ...body, program_slug: currentProgram?.slug,
        });
        setNotice(`${shelter.name} added to ${currentProgram?.brand_name ?? currentProgram?.name ?? 'this program'}.`);
      }
    } catch (e) { setError(errText(e, 'Could not save the shelter.')); }
    finally { setBusy(false); }
  };

  if (shelterId && existing.loading) return <Screen><Loading /></Screen>;
  if (shelterId && existing.error) {
    return <Screen><ErrorState message={existing.error} onRetry={existing.reload} /></Screen>;
  }
  return (
    <Screen>
      <Text style={typography.title}>{shelterId ? 'Edit shelter' : 'Add a shelter'}</Text>
      <Text style={typography.body}>
        Shelters belong to {currentProgram?.brand_name ?? currentProgram?.name ?? 'the selected program'}.
        Only the Program Supervisor adds or edits shelters.
      </Text>
      <TextField label="Shelter name" value={form.name}
        onChangeText={(v) => set({ name: v })} />
      <TextField label="City" value={form.city} onChangeText={(v) => set({ city: v })} />
      <TextField label="Area" value={form.area} onChangeText={(v) => set({ area: v })} />
      <TextField label="Address" value={form.address}
        onChangeText={(v) => set({ address: v })} />
      <TextField label="Meals needed each service" value={form.meals_needed}
        onChangeText={(v) => set({ meals_needed: v })} keyboardType="number-pad" />
      <TextField label="Shelter contact name" value={form.contact_name}
        onChangeText={(v) => set({ contact_name: v })} />
      <TextField label="Shelter contact phone" value={form.contact_phone}
        onChangeText={(v) => set({ contact_phone: v })} keyboardType="phone-pad" />
      <TextField label="Notes (delivery window, instructions)" value={form.notes}
        onChangeText={(v) => set({ notes: v })} multiline />
      <ToggleRow label="Active shelter" value={form.is_active}
        onChange={(v) => set({ is_active: v })}
        description="Inactive shelters disappear from signup and scheduling." />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={shelterId ? 'Save shelter' : 'Add shelter'}
        onPress={save} loading={busy} />
      <Button title="Back" variant="ghost" onPress={() => navigation.goBack()} />
    </Screen>
  );
}

/** Supervisor: every shift in the program, cook + delivery who. */
export function RosterScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const [shelterId, setShelterId] = useState<Id | undefined>();
  const [status, setStatus] = useState<string | undefined>();
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [applied, setApplied] = useState<{ from?: string; to?: string }>({});
  const roster = useAsync(
    () => (slug
      ? api.programRoster(slug, { shelter: shelterId, status, ...applied })
      : Promise.resolve([])),
    [slug, shelterId, status, applied]);

  return (
    <Screen>
      <Text style={typography.title}>Program roster</Text>
      <Text style={typography.small}>
        All shifts in {currentProgram?.brand_name ?? currentProgram?.name},
        with cook and delivery families. Tap a shift to assign or fix it.
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label="All shelters" selected={!shelterId}
          onPress={() => setShelterId(undefined)} />
        {(shelters.data ?? []).map((s) => (
          <Chip key={String(s.id)} label={s.name}
            selected={String(shelterId) === String(s.id)}
            onPress={() => setShelterId(s.id)} />
        ))}
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {[undefined, 'open', 'assigned', 'completed', 'cancelled'].map((s) => (
          <Chip key={s ?? 'any'} label={s ?? 'Any status'}
            selected={status === s} onPress={() => setStatus(s)} />
        ))}
      </View>
      <TextField label="From date (YYYY-MM-DD, optional)" value={from}
        onChangeText={setFrom} autoCapitalize="none" placeholder="2026-12-21" />
      <TextField label="To date (YYYY-MM-DD, optional)" value={to}
        onChangeText={setTo} autoCapitalize="none" placeholder="2027-01-31" />
      <Button title="Apply dates" variant="secondary"
        onPress={() => setApplied({
          from: from.trim() || undefined, to: to.trim() || undefined,
        })} />
      {roster.loading ? <Loading />
        : roster.error ? <ErrorState message={roster.error} onRetry={roster.reload} />
        : (roster.data ?? []).length === 0
          ? <EmptyState title="No shifts match"
              message="Try a wider date range, or add shifts from a shelter's Manage screen." />
          : (roster.data ?? []).map((row) => (
            <Pressable key={String(row.shift_id)}
              onPress={() => navigation.navigate('ShiftManage',
                { shiftId: row.shift_id })}>
              <Card>
                <Text style={typography.heading}>{row.shelter.name}</Text>
                <Text style={typography.body}>
                  {formatDate(row.date)}
                  {row.start_time ? ` · ${formatTime(row.start_time)}` : ''}
                  {row.meals_needed ? ` · ${row.meals_needed} meals` : ''}
                </Text>
                <Text style={typography.small}>
                  Cook: {row.cook_family?.name ?? 'open'} · Delivery:{' '}
                  {row.delivery_family?.name ?? 'open'}
                  {row.delivery_run_status ? ` (${row.delivery_run_status})` : ''}
                </Text>
                {row.status ? <Chip label={row.status} /> : null}
              </Card>
            </Pressable>))}
      <Button title="Refresh" variant="ghost" onPress={roster.reload} />
    </Screen>
  );
}

/** Supervisor: volunteer list, add phone-only volunteer, CSV entry. */
export function VolunteersScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const members = useAsync(
    () => (slug ? api.programMembers(slug) : Promise.resolve([])), [slug]);
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [attest, setAttest] = useState(false);
  const [attestBasis, setAttestBasis] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const add = async () => {
    if (!slug) return;
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number with country code.'); return; }
    if (attest && !attestBasis.trim()) {
      setError('Write the attestation basis, or untick the attestation. Without a basis the opt-in stays unknown and no shift messages are sent.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const added = await api.addProgramMember(slug, {
        phone: phone.trim(),
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
        ...(attest ? { whatsapp_opt_in_basis: attestBasis.trim() } : {}),
      });
      const optIn = added.whatsapp_opt_in?.status;
      setNotice((name.trim()
        ? `${name.trim()} added. If they have no account, they stay phone-only: shifts and party links reach them on WhatsApp, no app needed.`
        : 'Family added to this program.')
        + (optIn ? ` WhatsApp opt-in: ${OPT_IN_LABEL[optIn]}.` : ''));
      setName(''); setPhone(''); setEmail('');
      setAttest(false); setAttestBasis('');
      await members.reload();
    } catch (e) { setError(errText(e, 'Could not add that volunteer.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Volunteers</Text>
      <Text style={typography.small}>
        Volunteer families in {currentProgram?.brand_name ?? currentProgram?.name}.
        Phone-only volunteers need no account; if that phone later signs
        up, the record is claimed with history preserved.
      </Text>
      <Button title="Upload volunteers from CSV" variant="secondary"
        onPress={() => navigation.navigate('VolunteerImport')} />
      <Button title="Welcome trial batches" variant="secondary"
        onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
      <Button title="Duplicate-phone reviews" variant="secondary"
        onPress={() => navigation.navigate('DuplicateReviews')} />
      {members.loading ? <Loading />
        : members.error ? <ErrorState message={members.error} onRetry={members.reload} />
        : (members.data ?? []).length === 0
          ? <EmptyState title="No volunteer families yet"
              message="Share the program signup link, add one below, or upload a CSV." />
          : (members.data ?? []).map((m) => (
            <Pressable key={String(m.id)}
              onPress={() => (m.family_id ?? m.family?.id) && navigation.navigate(
                'VolunteerDetail', { familyId: (m.family_id ?? m.family!.id) })}>
              <Card>
                <Text style={typography.body}>
                  {m.family_name ?? m.family?.name ?? 'Family'}
                </Text>
                <Text style={typography.small}>
                  {[m.family?.city, m.family?.area].filter(Boolean).join(' · ')}
                  {m.family?.member_count ? ` · ${m.family.member_count} member(s)` : ''}
                  {m.joined_via ? ` · joined via ${m.joined_via}` : ''}
                  {m.status && m.status !== 'active' ? ` · ${m.status}` : ''}
                </Text>
                {(m.shelter_mappings ?? []).some((s) => s.is_active) ? (
                  <Text style={typography.small}>
                    Shelters:{' '}
                    {(m.shelter_mappings ?? []).filter((s) => s.is_active)
                      .map((s) => s.preferred
                        ? `${s.shelter_name} (preferred)` : s.shelter_name)
                      .join(', ')}
                  </Text>
                ) : null}
                <OptInChips
                  status={m.whatsapp_opt_in_status ?? m.whatsapp_opt_in?.status}
                  mode={m.whatsapp_scheduling_mode
                    ?? schedulingModeOf(m.whatsapp_opt_in)} />
                {welcomeBatchText(m.whatsapp_opt_in) ? (
                  <Text style={typography.small}>
                    {welcomeBatchText(m.whatsapp_opt_in)}
                  </Text>
                ) : null}
                <Text style={typography.small}>Tap for history, opt-in, edit, or remove.</Text>
              </Card>
            </Pressable>))}
      <Card>
        <Text style={typography.heading}>Add a volunteer by phone</Text>
        <Text style={typography.small}>
          With a name, a new phone-only volunteer is created (no login
          account). Without a name, an existing family with that phone
          is added to this program.
        </Text>
        <TextField label="Name (for a new phone-only volunteer)" value={name}
          onChangeText={setName} placeholder="e.g. Priya Sharma" />
        <TextField label="Mobile / WhatsApp number" value={phone}
          onChangeText={setPhone} keyboardType="phone-pad"
          placeholder="+1 425 555 0123" />
        <TextField label="Email (optional)" value={email} onChangeText={setEmail}
          keyboardType="email-address" autoCapitalize="none" />
        <CheckboxRow
          label="This existing volunteer agreed to WhatsApp coordination"
          description="Your attestation is recorded with your name and the basis below. Without it, opt-in stays unknown and no shift messages are sent."
          value={attest} onChange={(v) => {
            setAttest(v);
            if (v && !attestBasis.trim()) {
              setAttestBasis(
                'Existing volunteer agreed to WhatsApp coordination '
                + '(supervisor attestation)');
            }
          }} />
        {attest ? (
          <TextField label="Attestation basis" value={attestBasis}
            onChangeText={setAttestBasis} multiline
            placeholder="Existing volunteer agreed to WhatsApp coordination (supervisor attestation)" />
        ) : null}
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        <Button title="Add volunteer" onPress={add} loading={busy} />
      </Card>
    </Screen>
  );
}

/** Supervisor: one volunteer — edit, remove, past/future history. */
export function VolunteerDetailScreen(
  { route }: { route: { params: { familyId: Id } } },
) {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const familyId = route.params.familyId;
  const detail = useAsync(
    () => (slug ? api.programMember(slug, familyId) : Promise.resolve(undefined)),
    [slug, familyId]);
  const history = useAsync(
    () => (slug ? api.volunteerHistory(slug, familyId) : Promise.resolve(undefined)),
    [slug, familyId]);
  const [form, setForm] = useState({
    name: '', city: '', area: '', contact_email: '',
    primary_name: '', primary_phone: '',
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [optInChoice, setOptInChoice] =
    useState<RecordableOptInStatus>('attested');
  const [optInBasis, setOptInBasis] = useState('');
  const [optInBusy, setOptInBusy] = useState(false);
  const [optInNotice, setOptInNotice] = useState<string | undefined>();
  const [optInError, setOptInError] = useState<string | undefined>();

  useEffect(() => {
    const d = detail.data;
    if (d) {
      setForm({
        name: d.name ?? '', city: d.city ?? '', area: d.area ?? '',
        contact_email: d.contact_email ?? '',
        primary_name: d.primary_name ?? '', primary_phone: d.primary_phone ?? '',
      });
    }
  }, [detail.data]);

  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = async () => {
    if (!slug) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.updateProgramMember(slug, familyId, {
        name: form.name.trim(), city: form.city.trim(), area: form.area.trim(),
        contact_email: form.contact_email.trim(),
        primary_name: form.primary_name.trim(),
        primary_phone: form.primary_phone.trim(),
      });
      setNotice('Volunteer updated.');
      await detail.reload();
    } catch (e) { setError(errText(e, 'Could not save this volunteer.')); }
    finally { setBusy(false); }
  };
  const remove = async (hard: boolean) => {
    if (!slug) return;
    const ok = await confirmAction(
      hard ? 'Delete volunteer record?' : 'Remove from program?',
      hard
        ? 'Hard delete removes the family record entirely. It is refused if they have service/shift history or other program/role ties. The login user, if any, is kept.'
        : 'This soft-removes their membership in this program. History is kept and they can be re-added.',
      hard ? 'Delete' : 'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.removeProgramMember(slug, familyId, hard);
      setNotice(hard ? 'Volunteer record deleted.' : 'Removed from this program.');
      navigation.goBack();
    } catch (e) { setError(errText(e, 'Could not remove this volunteer.')); }
    finally { setBusy(false); }
  };

  const recordOptIn = async () => {
    if (!slug) return;
    if (!optInBasis.trim()) {
      setOptInError('A basis is required — say how this was agreed or confirmed. It is recorded with your name.');
      return;
    }
    if (optInChoice === 'opted_out') {
      const ok = await confirmAction(
        'Record a program opt-out?',
        'This removes the volunteer from the program and stops all '
        + 'program messages. Only record this if the volunteer asked '
        + 'to opt out.',
        'Record opt-out');
      if (!ok) return;
    }
    setOptInBusy(true); setOptInError(undefined); setOptInNotice(undefined);
    try {
      const result = await api.recordWhatsAppOptIn(
        slug, familyId, optInChoice, optInBasis.trim());
      const recorded = result.whatsapp_opt_in;
      setOptInNotice(
        `Recorded: ${OPT_IN_LABEL[recorded.status]}`
        + (recorded.status !== 'opted_out'
          ? ` · ${schedulingModeOf(recorded) === 'manual_only'
            ? 'manual-only (no auto-scheduling offers)'
            : 'auto-scheduling'}`
          : '')
        + '.');
      setOptInBasis('');
      await detail.reload();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // STOP/opt-out override refusal: surface it plainly, never
        // as a generic failure or a fake success.
        setOptInError(
          'Cannot override this opt-out. '
          + `${e.message} Nothing was changed.`);
        await detail.reload();
      } else {
        setOptInError(errText(e, 'Opt-in was not recorded. Nothing was changed.'));
      }
    } finally { setOptInBusy(false); }
  };

  if (detail.loading) return <Screen><Loading /></Screen>;
  if (detail.error) {
    return <Screen><ErrorState message={detail.error} onRetry={detail.reload} /></Screen>;
  }
  const counts = history.data?.counts;
  const optIn = detail.data?.whatsapp_opt_in;
  return (
    <Screen>
      <Text style={typography.title}>{detail.data?.name ?? 'Volunteer'}</Text>
      <Text style={typography.small}>
        {detail.data?.membership_status ? `Membership: ${detail.data.membership_status}` : ''}
        {detail.data?.joined_via ? ` · joined via ${detail.data.joined_via}` : ''}
        {detail.data?.member_count ? ` · ${detail.data.member_count} member(s)` : ''}
      </Text>
      <Card>
        <Text style={typography.heading}>WhatsApp opt-in</Text>
        {optIn ? (
          <>
            <OptInChips status={optIn.status} mode={schedulingModeOf(optIn)} />
            <Text style={typography.body}>{OPT_IN_HELP[optIn.status]}</Text>
            {optIn.status !== 'opted_out' ? (
              <Text style={typography.small}>
                {schedulingModeOf(optIn) === 'manual_only'
                  ? 'Manual-only: no auto-scheduling/offer messages; they can still pick shifts manually and get confirmations/reminders for shifts they chose.'
                  : 'Auto-scheduling: shift offers may be sent automatically.'}
              </Text>
            ) : null}
            {optIn.basis ? (
              <Text style={typography.small}>Basis: {optIn.basis}</Text>
            ) : null}
            <Text style={typography.small}>
              {optIn.source ? `Source: ${optIn.source.replace(/_/g, ' ')}. ` : ''}
              {optIn.recorded_by_phone
                ? `Recorded by ${optIn.recorded_by_phone}` : ''}
              {optIn.recorded_at
                ? ` · ${new Date(optIn.recorded_at).toLocaleString()}` : ''}
              {optIn.opted_out_at
                ? ` Opted out ${new Date(optIn.opted_out_at).toLocaleString()}.` : ''}
              {optIn.intro_sent_at
                ? ` Welcome sent ${new Date(optIn.intro_sent_at).toLocaleString()}.` : ''}
              {optIn.strictness === 'confirmation_required'
                ? ' This program requires volunteer-confirmed opt-in for shift messages.'
                : ''}
            </Text>
            {welcomeBatchText(optIn) ? (
              <>
                <Text style={typography.small}>{welcomeBatchText(optIn)}</Text>
                <Button title="Open welcome trial batches" variant="ghost"
                  onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
              </>
            ) : null}
            {optIn.status === 'opted_out' ? (
              <Text style={typography.body}>
                A supervisor cannot override a STOP opt-out. The
                volunteer must re-opt-in themselves: reply START, use
                a confirm link, or claim their record with explicit
                consent. Recording attested/confirmed below will be
                refused (409) for a STOP.
              </Text>
            ) : null}
          </>
        ) : (
          <Text style={typography.small}>
            No opt-in record was returned for this volunteer, so treat
            them as opt-in unknown: no shift messages until a basis is
            recorded.
          </Text>
        )}
        <Text style={typography.body}>Record opt-in / scheduling choice</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {([
            ['attested', 'Attested (existing volunteer agreed)'],
            ['confirmed', 'Confirmed by volunteer'],
            ['manual_only', 'Manual-only'],
            ['auto', 'Auto-scheduling'],
            ['opted_out', 'Program opt-out'],
          ] as [RecordableOptInStatus, string][]).map(([value, label]) => (
            <Chip key={value} label={label}
              selected={optInChoice === value}
              onPress={() => setOptInChoice(value)} />
          ))}
        </View>
        <TextField label="Basis (required, recorded with your name)"
          value={optInBasis} onChangeText={setOptInBasis} multiline
          placeholder="e.g. Existing volunteer agreed to WhatsApp coordination; confirmed at the shelter on Sunday" />
        {optInNotice ? <Notice message={optInNotice} tone="success" /> : null}
        {optInError ? <Notice message={optInError} tone="error" /> : null}
        <Button title="Record opt-in choice" loading={optInBusy}
          onPress={() => void recordOptIn()} />
      </Card>
      <Card>
        <Text style={typography.heading}>Edit volunteer</Text>
        <TextField label="Family name" value={form.name}
          onChangeText={(v) => set({ name: v })} />
        <TextField label="Primary contact name" value={form.primary_name}
          onChangeText={(v) => set({ primary_name: v })} />
        <TextField label="Primary phone (WhatsApp)" value={form.primary_phone}
          onChangeText={(v) => set({ primary_phone: v })} keyboardType="phone-pad" />
        <TextField label="Contact email" value={form.contact_email}
          onChangeText={(v) => set({ contact_email: v })}
          keyboardType="email-address" autoCapitalize="none" />
        <TextField label="City" value={form.city} onChangeText={(v) => set({ city: v })} />
        <TextField label="Area" value={form.area} onChangeText={(v) => set({ area: v })} />
        <Button title="Save changes" onPress={save} loading={busy} />
      </Card>
      <Text style={typography.heading}>Shift history</Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : (
          <>
            {counts ? (
              <Text style={typography.small}>
                {counts.upcoming} upcoming · {counts.past} past ·{' '}
                {counts.service_records} service record(s) · {counts.meals_served} meals
              </Text>
            ) : null}
            <Text style={typography.body}>Upcoming</Text>
            {(history.data?.upcoming_shifts ?? []).length === 0
              ? <Text style={typography.small}>No upcoming shifts.</Text>
              : history.data!.upcoming_shifts.map((o) => (
                <Card key={String(o.id)}>
                  <Text style={typography.body}>
                    {formatDate(o.shift?.date)}
                    {o.shift?.shelter?.name ? ` · ${o.shift.shelter.name}` : ''}
                  </Text>
                  <Text style={typography.small}>{o.role ?? ''} · {o.status ?? ''}</Text>
                </Card>))}
            <Text style={typography.body}>Past</Text>
            {(history.data?.past_shifts ?? []).length === 0
              ? <Text style={typography.small}>No past shifts in this program.</Text>
              : history.data!.past_shifts.map((o) => (
                <Card key={String(o.id)}>
                  <Text style={typography.body}>
                    {formatDate(o.shift?.date)}
                    {o.shift?.shelter?.name ? ` · ${o.shift.shelter.name}` : ''}
                  </Text>
                  <Text style={typography.small}>{o.role ?? ''} · {o.status ?? ''}</Text>
                </Card>))}
            {(history.data?.service_records ?? []).length ? (
              <>
                <Text style={typography.body}>Service records</Text>
                {history.data!.service_records.map((r) => (
                  <Card key={String(r.id)}>
                    <Text style={typography.body}>
                      {formatDate(r.service_date)}
                      {r.kind ? ` · ${r.kind}` : ''}
                      {r.meals_served ? ` · ${r.meals_served} meals` : ''}
                    </Text>
                  </Card>))}
              </>
            ) : null}
          </>
        )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Remove from program" variant="danger" disabled={busy}
        onPress={() => void remove(false)} />
      <Button title="Hard delete (no history only)" variant="ghost" disabled={busy}
        onPress={() => void remove(true)} />
    </Screen>
  );
}

const IMPORT_STATUS_LABEL: Record<string, string> = {
  create: 'Will create (phone-only, no account)',
  duplicate_review: 'Duplicate phone — will be queued for merge review',
  error: 'Error',
  created: 'Created',
  queued_for_review: 'Queued for duplicate-phone merge review',
};

/** Supervisor: CSV upload — paste or pick a file, attest WhatsApp
 * opt-in for existing volunteers, preview, confirm. Duplicate phones
 * queue for merge review; welcomes send as a staged trial batch. */
export function VolunteerImportScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const [csv, setCsv] = useState('');
  const [preview, setPreview] = useState<ImportPreview | undefined>();
  const [result, setResult] = useState<ImportConfirm | undefined>();
  const [attest, setAttest] = useState(false);
  const [basis, setBasis] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();

  // Attestation payload for preview/confirm: edited basis text when
  // present, else the attest flag (server's standard basis). No
  // attestation -> rows stay opt-in unknown, no shift messages.
  const attestation = () => {
    if (!attest) return undefined;
    return basis.trim()
      ? { whatsapp_opt_in_basis: basis.trim() }
      : { attest_whatsapp_opt_in: true };
  };
  const invalidatePreview = (why: string) => {
    if (preview) {
      setPreview(undefined);
      setNotice(`${why} Preview again so the per-row opt-in states are exact before you confirm.`);
    }
  };

  const pickFile = async () => {
    setError(undefined);
    try {
      const picked = await DocumentPicker.getDocumentAsync({
        type: ['text/csv', 'text/comma-separated-values', 'text/plain'],
        copyToCacheDirectory: true,
      });
      if (picked.canceled || !picked.assets?.[0]) return;
      const asset = picked.assets[0];
      // Web: expo-file-system cannot read picker URIs; the asset
      // carries a File/Blob (or a blob: URI fetch can read).
      const webFile = (asset as { file?: Blob }).file;
      const text = Platform.OS === 'web'
        ? (webFile ? await webFile.text()
          : await (await fetch(asset.uri)).text())
        : await FileSystem.readAsStringAsync(asset.uri);
      setCsv(text);
      setPreview(undefined); setResult(undefined);
    } catch (e) { setError(errText(e, 'Could not read that file.')); }
  };
  const runPreview = async () => {
    if (!slug) return;
    if (!csv.trim()) { setError('Paste CSV rows or pick a CSV file first.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined); setResult(undefined);
    try {
      const next = await api.importVolunteersPreview(slug, csv, attestation());
      setPreview(next);
      // Pre-fill the suggested basis so the supervisor sees (and can
      // edit) the exact attestation wording before confirming.
      if (!basis.trim() && next.suggested_whatsapp_opt_in_basis) {
        setBasis(next.suggested_whatsapp_opt_in_basis);
      }
    } catch (e) { setError(errText(e, 'Preview failed. Nothing was written.')); }
    finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!slug || !preview) return;
    if (attest && !basis.trim()) {
      setError('The attestation basis is empty. Preview fills in the suggested wording — check it, or untick the attestation.');
      return;
    }
    const ok = await confirmAction(
      'Confirm volunteer upload?',
      `${preview.summary.create} new phone-only volunteer(s) will be created. `
      + `${preview.summary.duplicate_review} duplicate-phone row(s) will be `
      + 'queued for merge review (not skipped, not merged). '
      + `${preview.summary.error} error row(s) will not be created. `
      + (attest
        ? 'Your WhatsApp opt-in attestation will be recorded for rows '
          + 'without their own basis. Welcome messages send as a staged '
          + 'trial batch: the first batch sends, then sending pauses '
          + 'for your review.'
        : 'No attestation: opt-in stays unknown and no shift or '
          + 'welcome messages are sent until a basis is recorded.'),
      'Confirm upload');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      setResult(await api.importVolunteersConfirm(slug, csv, attestation()));
      setPreview(undefined);
    } catch (e) {
      setError(errText(e, 'Upload failed. Check the volunteer list before retrying, so nobody is uploaded twice.'));
    } finally { setBusy(false); }
  };

  const rowLine = (r: ImportPreview['rows'][number]) => (
    <View key={`${r.status}-${r.row}`} style={{ gap: 2 }}>
      <Text style={typography.body}>
        {r.row}. {r.name || '(no name)'} · {r.phone || '(no phone)'}
        {r.shelter_preference ? ` · ${r.shelter_preference}` : ''}
      </Text>
      <Text style={typography.small}>
        {IMPORT_STATUS_LABEL[r.status] ?? r.status}
        {r.errors?.length ? ` — ${r.errors.join('; ')}` : ''}
      </Text>
      {r.whatsapp_opt_in_status ? (
        <OptInChips status={r.whatsapp_opt_in_status} />
      ) : null}
      {r.whatsapp_opt_in_status === 'unknown' ? (
        <Text style={typography.small}>
          No opt-in basis for this row: no welcome or shift messages
          until a basis is recorded.
        </Text>
      ) : null}
    </View>
  );

  return (
    <Screen>
      <Text style={typography.title}>Upload volunteers</Text>
      <Text style={typography.body}>
        CSV columns: name, phone, email (optional), shelter (optional —
        shelter name or code in this program; also maps them to it),
        whatsapp_opt_in_basis (optional, per row), date_of_birth /
        facebook_id / instagram_id (optional, stored unverified until
        the person confirms their own details). New volunteers are
        phone-only: no account is created.
      </Text>
      <Button title="Pick a CSV file" variant="secondary" onPress={pickFile} />
      <TextField label="…or paste CSV here" value={csv} onChangeText={(v) => {
        setCsv(v); setPreview(undefined); setResult(undefined);
      }} multiline autoCapitalize="none"
        placeholder={'name,phone,email,shelter\nPriya Sharma,+14255550123,priya@example.com,Sophia\'s Way'} />
      <Card>
        <Text style={typography.heading}>WhatsApp opt-in attestation</Text>
        <CheckboxRow
          label="These are existing volunteers who agreed to WhatsApp coordination"
          description="You are recorded as the attester, with the basis below. Rows with their own whatsapp_opt_in_basis column keep theirs. Without attestation, opt-in stays unknown and no welcome or shift messages are sent."
          value={attest}
          onChange={(v) => {
            setAttest(v);
            invalidatePreview('Attestation changed.');
          }} />
        <TextField label="Attestation basis (pre-filled from preview; edit if needed)"
          value={basis}
          onChangeText={(v) => {
            setBasis(v);
            invalidatePreview('Attestation basis changed.');
          }}
          multiline autoCapitalize="none"
          placeholder="Preview fills in the suggested wording"
          hint="Each added volunteer gets a WhatsApp welcome (approved list, reply YES to stay on auto-scheduling, MANUAL for manual-only, LEAVE to leave the program, STOP to stop all messages), sent in staged trial batches." />
      </Card>
      {notice ? <Notice message={notice} /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Preview (writes nothing)" onPress={runPreview} loading={busy} />
      {preview ? (
        <Card>
          <Text style={typography.heading}>Preview</Text>
          <Text style={typography.body}>
            {preview.summary.total} row(s): {preview.summary.create} create,{' '}
            {preview.summary.duplicate_review} duplicate phone (queued for
            merge review), {preview.summary.error} error.
          </Text>
          {preview.rows.map(rowLine)}
          <Button title="Confirm upload" onPress={confirm} loading={busy} />
        </Card>
      ) : null}
      {result ? (
        <Card>
          <Text style={typography.heading}>Upload complete</Text>
          <Text style={typography.body}>
            {result.summary.created} created, {result.summary.queued} queued
            for duplicate-phone merge review, {result.summary.errors}{' '}
            error(s) of {result.summary.total} row(s).
          </Text>
          {result.created.map(rowLine)}
          {result.queued.map(rowLine)}
          {result.errors.map(rowLine)}
          {result.summary.queued > 0 ? (
            <Button title="Review duplicate phones" variant="secondary"
              onPress={() => navigation.navigate('DuplicateReviews')} />
          ) : null}
          <Text style={typography.heading}>Welcome trial batch</Text>
          {result.whatsapp_send_batch ? (
            <>
              <BatchSummary batch={result.whatsapp_send_batch} />
              <Text style={typography.small}>
                Only the first trial batch has sent. Review replies and
                opt-outs before continuing — the next batch never
                auto-sends.
              </Text>
              <Button title="Review welcome trial batch" variant="secondary"
                onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
            </>
          ) : (
            <Text style={typography.body}>
              No welcome trial batch was started for this upload (for
              example, no new volunteer had an opt-in basis, welcomes
              were already sent, or a batch is already awaiting your
              review).
            </Text>
          )}
        </Card>
      ) : null}
    </Screen>
  );
}

/** Supervisors list. Appoint/remove is global-admin only. */
export function SupervisorsScreen() {
  const { currentProgram, isAdmin } = useAuth();
  const slug = currentProgram?.slug;
  const supervisors = useAsync(
    () => (slug ? api.programSupervisors(slug) : Promise.resolve([])), [slug]);
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const add = async () => {
    if (!slug) return;
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.addProgramSupervisor(slug, phone.trim(), name.trim() || undefined);
      setNotice('Supervisor appointed. No volunteer profile was created for them.');
      setPhone(''); setName('');
      await supervisors.reload();
    } catch (e) { setError(errText(e, 'Could not appoint that supervisor.')); }
    finally { setBusy(false); }
  };
  const remove = async (userId: Id, label: string) => {
    if (!slug) return;
    const ok = await confirmAction('Remove supervisor?',
      `${label} will lose supervisor access to this program. Other supervisors keep working.`,
      'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try { await api.removeProgramSupervisor(slug, userId); await supervisors.reload(); }
    catch (e) { setError(errText(e, 'Could not remove that supervisor.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Program Supervisors</Text>
      <Text style={typography.body}>
        A program can have several supervisors. Appointing or removing
        supervisors is global-admin only — a supervisor cannot mint or
        remove peers, and the last active supervisor cannot be removed.
      </Text>
      {supervisors.loading ? <Loading />
        : supervisors.error ? <ErrorState message={supervisors.error} onRetry={supervisors.reload} />
        : (supervisors.data ?? []).length === 0
          ? <EmptyState title="No supervisors listed" />
          : (supervisors.data ?? []).map((s) => (
            <Card key={String(s.id)}>
              <Text style={typography.body}>{s.user_name || 'Supervisor'}</Text>
              <Text style={typography.small}>
                {s.user_phone ?? ''}{s.is_active === false ? ' · inactive' : ''}
              </Text>
              {isAdmin && s.is_active !== false ? (
                <Button title="Remove supervisor" variant="danger" disabled={busy}
                  onPress={() => void remove(s.user, s.user_name || s.user_phone || 'This supervisor')} />
              ) : null}
            </Card>))}
      {isAdmin ? (
        <Card>
          <Text style={typography.heading}>Appoint a supervisor (admin)</Text>
          <TextField label="Name" value={name} onChangeText={setName} />
          <TextField label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            hint="Creates a login only if needed — never a family/volunteer profile." />
          <Button title="Appoint supervisor" onPress={add} loading={busy} />
        </Card>
      ) : (
        <Notice message="You can view supervisors here. Ask a global admin to appoint or remove one." />
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}

/** Coordinators of one shelter (multiple allowed). Supervisor adds/removes. */
export function CoordinatorsScreen(
  { route }: { route: { params: { shelterId: Id; shelterName?: string } } },
) {
  const { isSupervisor } = useAuth();
  const { shelterId, shelterName } = route.params;
  const coordinators = useAsync(
    () => api.shelterCoordinators(shelterId), [shelterId]);
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const add = async () => {
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.addShelterCoordinator(shelterId, phone.trim(), name.trim() || undefined);
      setNotice('Coordinator appointed for this shelter. No volunteer profile was created.');
      setPhone(''); setName('');
      await coordinators.reload();
    } catch (e) { setError(errText(e, 'Could not appoint that coordinator.')); }
    finally { setBusy(false); }
  };
  const remove = async (userId: Id, label: string) => {
    const ok = await confirmAction('Remove coordinator?',
      `${label} will no longer coordinate this shelter. Other coordinators keep working.`,
      'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try { await api.removeShelterCoordinator(shelterId, userId); await coordinators.reload(); }
    catch (e) { setError(errText(e, 'Could not remove that coordinator.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Coordinators</Text>
      <Text style={typography.body}>
        {shelterName ? `${shelterName} · ` : ''}
        A shelter can have several coordinators, and a coordinator may
        coordinate several shelters without being a volunteer.
      </Text>
      {coordinators.loading ? <Loading />
        : coordinators.error ? <ErrorState message={coordinators.error} onRetry={coordinators.reload} />
        : (coordinators.data ?? []).length === 0
          ? <EmptyState title="No coordinators yet"
              message={isSupervisor ? 'Appoint one below by phone.' : 'Ask the Program Supervisor to appoint one.'} />
          : (coordinators.data ?? []).map((c) => (
            <Card key={String(c.id)}>
              <Text style={typography.body}>{c.user_name || 'Coordinator'}</Text>
              <Text style={typography.small}>
                {c.user_phone ?? ''}{c.is_active === false ? ' · inactive' : ''}
              </Text>
              {isSupervisor && c.is_active !== false ? (
                <Button title="Remove coordinator" variant="danger" disabled={busy}
                  onPress={() => void remove(c.user, c.user_name || c.user_phone || 'This coordinator')} />
              ) : null}
            </Card>))}
      {isSupervisor ? (
        <Card>
          <Text style={typography.heading}>Appoint a coordinator</Text>
          <TextField label="Name" value={name} onChangeText={setName} />
          <TextField label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            hint="Creates a login only if needed — never a family/volunteer profile." />
          <Button title="Appoint coordinator" onPress={add} loading={busy} />
        </Card>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}
