import React, { useCallback, useEffect, useRef, useState } from 'react';
import { displayName, isUnnamed } from '../utils/displayName';
import { Image, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as DocumentPicker from 'expo-document-picker';
import * as FileSystem from 'expo-file-system';
import { api, ApiError, IS_SIMULATION_ENV } from '../api/client';
import type {
  Id, ImportConfirm, ImportPreview, PastCookPhoto, Shelter,
  SupervisorFamilyMember,
} from '../api/types';
import {
  autoSchedulingEligibleFrom, BatchSummary, eligibilityText,
  lastSuccessfulCookingPartyDate, mainShelterOf, offeredSundayOf,
  offeredSundayText, schedulingModeOf,
} from '../components/guardrails';
import {
  Avatar, Button, Card, CheckboxRow, Chip, confirmAction, EmptyState, ErrorState, IconLabel, ListRow,
  Loading, LogoHeader, Notice, Screen, ShelterPicker, TextField, ToggleRow,
} from '../components/ui';
import { GenerateSundaysButton } from '../components/GenerateSundays';
import { roleSummary, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, looksLikePhone } from '../utils/format';
import { groupOffers, groupServiceRecords } from '../utils/historyGroups';
import { joinedViaLabel, roleLabel, statusLabel } from '../utils/labels';
import { shareOrCopy } from '../utils/share';
import { absoluteSignupUrl } from '../utils/signupLink';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/** Past cooking pics, horizontal scroll. No pics: renders
 * nothing (graceful none, no empty placeholder). */
function PastCookPhotos({ photos, size = 72 }: {
  photos?: PastCookPhoto[]; size?: number;
}) {
  const pics = (photos ?? []).filter((p) => p.url);
  if (!pics.length) return null;
  return (
    <ScrollView horizontal showsHorizontalScrollIndicator={false}
      contentContainerStyle={{ gap: 8, paddingVertical: 4 }}>
      {pics.map((photo, i) => (
        <Image key={`${photo.url}-${i}`} source={{ uri: photo.url }}
          style={{ width: size, height: size, borderRadius: 10 }}
          accessibilityLabel={photo.caption
            || `Past cooking photo${photo.date ? `, ${photo.date}` : ''}`} />
      ))}
    </ScrollView>
  );
}

/**
 * Program-first entry: with several programs, choosing one is the first
 * step after login. Roles per program are shown because capabilities
 * follow the role in the selected program.
 */
export function ProgramSelectScreen() {
  const navigation = useNavigation();
  const {
    rolePrograms, currentProgram, setCurrentProgram, user, signOut,
    refreshSession,
  } = useAuth();
  const canJoin = (navigation.getState()?.routeNames ?? [])
    .includes('JoinProgram');
  const choose = (slug: string) => {
    const program = rolePrograms.find((p) => p.slug === slug);
    if (!program) return;
    setCurrentProgram(program);
    if (navigation.canGoBack()) navigation.goBack();
  };
  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Where are you serving?</Text>
      <Text style={typography.body}>
        {user?.name ? `Namaste, ${user.name}. ` : ''}
        {rolePrograms.length > 1
          ? 'You serve with more than one group. Pick the one you want '
            + 'to see now — you can switch any time.'
          : 'Pick your group to continue, or join Annalakshmi below.'}
      </Text>
      {rolePrograms.length === 0 ? (
        <EmptyState title="You have not joined yet"
          message="Join Annalakshmi as a volunteer family, or refresh if an organizer just added you."
          actionTitle={canJoin ? 'Join Annalakshmi' : 'Refresh'}
          onAction={() => (canJoin
            ? (navigation as Nav).navigate('JoinProgram')
            : void refreshSession())} />
      ) : null}
      {rolePrograms.map((p) => (
        <Pressable key={p.slug} onPress={() => choose(p.slug)}
          accessibilityRole="button">
          <Card>
            <Text style={typography.heading}>
              {p.brand_name ?? p.name}{p.city ? ` · ${p.city}` : ''}
            </Text>
            {p.tagline ? <Text style={typography.small}>{p.tagline}</Text> : null}
            <Text style={typography.body}>You are: {roleSummary(p)}</Text>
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
 * claimed volunteer joining another program. Organizer
 * users are never forced through family registration — this screen is
 * only for becoming a volunteer.
 */
export function JoinProgramScreen({ onFinish }: { onFinish?: () => void }) {
  const navigation = useNavigation();
  const {
    pendingSignup, setPendingSignup, currentProgram, hasFamily,
    refreshSession, signOut, user, markJoinedOptimistic,
  } = useAuth();
  const [slug, setSlug] = useState(
    pendingSignup.programSlug ?? currentProgram?.slug ?? '');
  // Signup does not ask for a shelter and never joins one; a
  // legacy shelter slug in a signup link is ignored. An organizer
  // sets the main shelter for automatic offers.
  const shelterSlug = pendingSignup.shelterSlug ?? '';
  const [familyName, setFamilyName] = useState(pendingSignup.familyName ?? '');
  const [yourName, setYourName] = useState(pendingSignup.yourName ?? '');
  const needsFamilyName = Boolean(
    user?.profile_setup_reasons?.includes('family_name'));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [joined, setJoined] = useState(false);
  // No silent catch: a mistyped signup code shows inline under the
  // field instead of looking like nothing happened.
  const programInfo = useAsync(
    () => (slug.trim() ? api.publicProgram(slug.trim())
      : Promise.resolve(undefined)), [slug]);
  const codeError = slug.trim()
    && slug.trim() !== currentProgram?.slug
    && !programInfo.loading && programInfo.error
    ? 'That signup code did not match. Check the code in your signup '
      + 'link (it looks like sewa-annalakshmi), or ask whoever shared '
      + 'it for a fresh link.'
    : undefined;
  const fromLink = Boolean(pendingSignup.programSlug);
  const routeNames = navigation.getState()?.routeNames ?? [];
  const canRegisterFlow = routeNames.includes('FamilyRegistration');

  const goHome = () => {
    // Optimistic navigate-home: never leave a joined user sitting
    // on this screen waiting for a refresh (the old dead-end).
    if (routeNames.includes('Tabs')) {
      (navigation as Nav).reset({ index: 0, routes: [{ name: 'Tabs' }] });
    } else if (onFinish) {
      onFinish();
    } else if (navigation.canGoBack()) {
      navigation.goBack();
    }
  };
  const join = async () => {
    const programSlug = slug.trim();
    if (!programSlug) { setError('Enter the code from your signup link.'); return; }
    if (codeError) { setError(codeError); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      if (!hasFamily || needsFamilyName) {
        if (!familyName.trim()
          || ['my family', 'family', 'unknown', 'me']
            .includes(familyName.trim().toLowerCase())) {
          setError('Enter your real family name (for example Sharma '
            + 'family), so thank-you posts do not say My family.');
          setBusy(false);
          return;
        }
        await api.createFamily({
          name: familyName.trim(), program_slug: programSlug,
          ...(yourName.trim() ? { primary_name: yourName.trim() } : {}),
          ...(shelterSlug.trim() ? { shelter_slug: shelterSlug.trim() } : {}),
        });
      } else {
        await api.joinProgram(programSlug, shelterSlug.trim() || undefined);
      }
      setJoined(true);
      // Mark joined locally first so the root navigator flips to
      // Home even if the session refresh is slow or fails, then
      // navigate home; refresh reconciles in the background.
      markJoinedOptimistic(programSlug,
        programInfo.data?.brand_name ?? programInfo.data?.name);
      goHome();
      void refreshSession();
    } catch (e) { setError(errText(e, 'Could not join Annalakshmi.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <LogoHeader compact />
      <Text style={typography.title}>Join Annalakshmi</Text>
      <Text style={typography.body}>
        {user?.phone
          ? `Signed in as •••${user.phone.slice(-4)}. ` : ''}
        Join as a volunteer family.
        If an organizer added you by phone before, signing in with
        that number brings back your past Sundays.
      </Text>
      <Card>
        <Text style={typography.heading}>Join as a volunteer family</Text>
        {fromLink || programInfo.data ? (
          <Text style={typography.body}>
            Joining {programInfo.data?.brand_name ?? programInfo.data?.name
              ?? 'Annalakshmi'}
          </Text>
        ) : (
          <TextField label="Signup code (from your signup link)" value={slug}
            onChangeText={(v) => { setSlug(v); setError(undefined); }}
            autoCapitalize="none"
            placeholder="e.g. sewa-annalakshmi"
            hint={codeError
              ?? (slug.trim() && programInfo.loading
                ? 'Checking that code…' : undefined)} />
        )}
        {!hasFamily || needsFamilyName ? (
          <>
            <TextField label="Family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family"
              hint="Your real family name, for thank-you posts. Your family serves as one unit; members can be added later." />
            <TextField label="Your name" value={yourName}
              onChangeText={setYourName} placeholder="e.g. Priya Sharma" />
          </>
        ) : null}
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        <Button title={joined ? 'Joined ✓'
            : hasFamily && !needsFamilyName ? 'Join Annalakshmi'
            : 'Register family and join'}
          onPress={join} loading={busy} disabled={joined || Boolean(codeError)} />
        {joined ? (
          <Button title="Go to home" variant="secondary" onPress={goHome} />
        ) : null}
        {canRegisterFlow && !hasFamily ? (
          <Button title="Add family members now instead" variant="ghost"
            onPress={() => {
              // Carry what was typed across the bridge; the fuller
              // registration flow starts with it filled in.
              setPendingSignup({
                programSlug: slug.trim() || pendingSignup.programSlug,
                shelterSlug: shelterSlug.trim() || pendingSignup.shelterSlug,
                familyName: familyName.trim() || undefined,
                yourName: yourName.trim() || undefined,
              });
              (navigation as Nav).navigate('FamilyRegistration' as never);
            }} />
        ) : null}
      </Card>
      <Button title="Sign out" variant="ghost" onPress={() => void signOut()} />
    </Screen>
  );
}

/** Manage tab: organizer sections for the whole program, organizer
 * sections scoped to their own shelters. */
export function ManageHubScreen() {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isOrganizer,
    coordinatorShelterIds, organizerShelterIds,
  } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug, true) : Promise.resolve([])), [slug]);
  const myShelters = (shelters.data ?? []).filter(s => isSupervisor
    || coordinatorShelterIds.includes(String(s.id))
    || organizerShelterIds.includes(String(s.id)));
  // Waiting-work badges so Manage shows where action is needed.
  const waiting = useAsync(async () => {
    if (!slug) return undefined;
    const home = await api.homeSummary(slug);
    return home.attention ?? undefined;
  }, [slug]);
  const att = waiting.data;

  if (!currentProgram) {
    return <Screen><EmptyState title="Choose where you serve first"
      message="Pick your group, then Manage appears here."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  return (
    <Screen>
      <Text style={typography.title}>Manage</Text>
      <Text style={typography.body}>
        {currentProgram.brand_name ?? currentProgram.name} · {roleSummary(currentProgram)}
      </Text>
      {isSupervisor ? (<>
        <ListRow icon="calendar" title="Sundays"
          subtitle="One list: needs action, open, cook together"
          badgeCount={(att?.applications_pending ?? 0)
            + (att?.unfilled_14d ?? 0)}
          onPress={() => navigation.navigate('Tabs',
            { screen: 'Shifts', params: { filter: 'needs' } })} />
        <ListRow icon="people" title="Volunteers"
          badgeCount={(att?.auto_scheduling_requests ?? 0)
            + (att?.needs_name ?? 0) + (att?.inactive ?? 0)}
          onPress={() => navigation.navigate('Volunteers')} />
        <ListRow icon="heart" title="Thank-you posts"
          subtitle="Ready to post, waiting for pics, drafts to approve"
          badgeCount={(att?.ready_for_post ?? 0)
            + (att?.waiting_for_pics ?? 0)
            + (att?.recognition_drafts ?? 0)
            + (att?.approved_unpublished ?? 0)}
          onPress={() => navigation.navigate('RecognitionQueue')} />
        <ListRow icon="people-circle" title="Waitlist"
          subtitle="Families waiting for a Sunday"
          badgeCount={att?.waitlist_waiting ?? 0}
          onPress={() => navigation.navigate('Waitlist',
            { organizer: true })} />
        <ListRow icon="settings" title="Setup"
          badgeCount={(att?.duplicate_reviews_open ?? 0)
            + (att?.claim_conflicts_open ?? 0)}
          onPress={() => navigation.navigate('SetupHub')} />
        <GenerateSundaysButton onDone={() => shelters.reload()} />
      </>) : null}
      {!isSupervisor && (isCoordinator || isOrganizer) ? (<>
        <ListRow icon="calendar" title="Sundays"
          subtitle="One list: needs action, open, cook together"
          badgeCount={(att?.applications_pending ?? 0)
            + (att?.unfilled_14d ?? 0)}
          onPress={() => navigation.navigate('Tabs',
            { screen: 'Shifts', params: { filter: 'needs' } })} />
        <ListRow icon="people" title="Volunteers"
          badgeCount={(att?.auto_scheduling_requests ?? 0)
            + (att?.needs_name ?? 0) + (att?.inactive ?? 0)}
          onPress={() => navigation.navigate('Volunteers')} />
        <ListRow icon="camera" title="Thank-you posts"
          subtitle="Ready to post, waiting for pics, drafts for your shelters"
          badgeCount={(att?.ready_for_post ?? 0)
            + (att?.waiting_for_pics ?? 0)
            + (att?.recognition_drafts ?? 0)
            + (att?.approved_unpublished ?? 0)}
          onPress={() => navigation.navigate('RecognitionQueue')} />
        <ListRow icon="people-circle" title="Waitlist"
          subtitle="Families waiting for a Sunday"
          badgeCount={att?.waitlist_waiting ?? 0}
          onPress={() => navigation.navigate('Waitlist',
            { organizer: true })} />
      </>) : null}
      <Text style={typography.heading}>
        {isSupervisor ? 'Shelters' : 'Your shelters'}
      </Text>
      {!isSupervisor && (isCoordinator || isOrganizer) ? (
        <Text style={typography.small}>
          You organize {myShelters.length} {myShelters.length === 1 ? 'shelter' : 'shelters'}.
          Sunday assignments, asks to serve, main-shelter families, menus and
          thank-you approval for your shelter are under Manage shelter.
        </Text>
      ) : null}
      {shelters.loading ? <Loading />
        : shelters.error ? <ErrorState message={shelters.error} onRetry={shelters.reload} />
        : myShelters.length === 0
          ? <EmptyState title="No shelters to manage"
              message={isSupervisor
                ? 'Add the first shelter to start scheduling Sundays.'
                : 'No shelter is assigned to you yet. Ask an organizer, then check Sundays.'}
              actionTitle={isSupervisor ? 'Add a shelter' : 'See Sundays'}
              onAction={() => (isSupervisor
                ? navigation.navigate('ShelterEdit', {})
                : navigation.navigate('Tabs',
                  { screen: 'Shifts', params: { filter: 'needs' } }))} />
          : (<>
              {myShelters.filter((sh) => sh.is_active !== false).map(s => (
                <ListRow icon="home" key={String(s.id)} title={s.name}
                  subtitle={[s.city, s.area].filter(Boolean).join(' · ')
                    + (s.meals_needed ? ` · ${s.meals_needed} meals` : '')}
                  onPress={() => navigation.navigate('ShelterManage',
                    { shelterId: s.id, shelterName: s.name })} />))}
              {myShelters.some((sh) => sh.is_active === false) ? (<>
                <Text style={typography.heading}>Closed shelters</Text>
                {myShelters.filter((sh) => sh.is_active === false).map(s => (
                  <ListRow icon="home" key={String(s.id)} title={s.name}
                    subtitle="Closed. Tap to reopen"
                    onPress={() => navigation.navigate('ShelterManage',
                      { shelterId: s.id, shelterName: s.name,
                        section: 'closure' })} />))}
              </>) : null}
            </>)}
    </Screen>
  );
}


/** Setup: everything that is not day-to-day, one level down. */
export function SetupHubScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const waiting = useAsync(async () => {
    if (!slug) return undefined;
    return (await api.homeSummary(slug)).attention ?? undefined;
  }, [slug]);
  const att = waiting.data;
  return (
    <Screen>
      <Text style={typography.title}>Setup</Text>
      <Text style={typography.body}>
        Occasional jobs, kept out of day-to-day Manage.
      </Text>
      <ListRow icon="cloud-upload" title="Upload volunteers"
        subtitle="Add many families from a list"
        onPress={() => navigation.navigate('VolunteerImport')} />
      <ListRow icon="cloud-upload" title="Import past meals"
        subtitle="Sundays served before this app"
        onPress={() => navigation.navigate('HistoryImport')} />
      <ListRow icon="people" title="Family cleanup"
        subtitle="Merge duplicates, remove name-only records"
        onPress={() => navigation.navigate('FamilyCleanup')} />
      <ListRow icon="logo-whatsapp" title="Welcome messages"
        subtitle="First WhatsApp messages, sent in small groups"
        onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
      {IS_SIMULATION_ENV ? (
        <ListRow icon="flask" title="WhatsApp preview links"
          subtitle="Preview only — see replies without sending"
          onPress={() => navigation.navigate('SimulationLinks')} />
      ) : null}
      <ListRow icon="copy" title="Same phone number twice"
        subtitle="Uploads that need your decision"
        badgeCount={att?.duplicate_reviews_open ?? 0}
        onPress={() => navigation.navigate('DuplicateReviews')} />
      <ListRow icon="link" title="Matched records"
        subtitle="Volunteers who signed in and matched their old record"
        badgeCount={att?.claim_conflicts_open ?? 0}
        onPress={() => navigation.navigate('ClaimEvents')} />
      <ListRow icon="people" title="Volunteers needing attention"
        subtitle="Auto-scheduling asks, names to fix, families away a while"
        badgeCount={(att?.auto_scheduling_requests ?? 0)
          + (att?.needs_name ?? 0) + (att?.inactive ?? 0)}
        onPress={() => navigation.navigate('Volunteers',
          { filter: 'auto_requested' })} />
      <ListRow icon="people-circle" title="Organizers"
        subtitle="Who can organize, and for which shelters"
        onPress={() => navigation.navigate('Supervisors')} />
      <ListRow icon="add-circle" title="Add shelter"
        subtitle="A new place your families serve"
        onPress={() => navigation.navigate('ShelterEdit', {})} />
      <ListRow icon="options" title="Annalakshmi settings"
        subtitle="Name, city and the signup link families see"
        onPress={() => navigation.navigate('ProgramSettings')} />
      <ListRow icon="share-social" title="WhatsApp / Facebook / Instagram"
        subtitle="Accounts used for messages and thank-you posts"
        onPress={() => navigation.navigate('ChannelSettings')} />
    </Screen>
  );
}

/** Organizer: add/edit a shelter in the selected program. */
export function ShelterEditScreen({ route }: { route: { params?: { shelterId?: Id } } }) {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const shelterId = route.params?.shelterId;
  const existing = useAsync(
    () => (shelterId ? api.shelter(shelterId) : Promise.resolve(undefined)),
    [shelterId]);
  const [form, setForm] = useState({
    name: '', city: '', area: '', address: '', meals_needed: '',
    latitude: '', longitude: '',
    contact_name: '', contact_phone: '', notes: '', is_active: true,
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [savedShelter, setSavedShelter] = useState<Shelter | undefined>();

  useEffect(() => {
    const s = existing.data;
    if (s) {
      setForm({
        name: s.name ?? '', city: s.city ?? '', area: s.area ?? '',
        address: s.address ?? '',
        meals_needed: s.meals_needed ? String(s.meals_needed) : '',
        latitude: s.latitude != null ? String(s.latitude) : '',
        longitude: s.longitude != null ? String(s.longitude) : '',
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
    const latitude = form.latitude.trim() ? Number(form.latitude) : null;
    const longitude = form.longitude.trim() ? Number(form.longitude) : null;
    if ((latitude !== null && (!Number.isFinite(latitude)
          || latitude < -90 || latitude > 90))
        || (longitude !== null && (!Number.isFinite(longitude)
          || longitude < -180 || longitude > 180))) {
      setError('Latitude/longitude look wrong. Leave blank if unsure.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    const body: Partial<Shelter> = {
      name: form.name.trim(), city: form.city.trim(), area: form.area.trim(),
      address: form.address.trim(), meals_needed: meals,
      latitude, longitude,
      contact_name: form.contact_name.trim(),
      contact_phone: form.contact_phone.trim(), notes: form.notes.trim(),
      is_active: form.is_active,
    };
    try {
      if (shelterId) {
        const shelter = await api.updateShelter(shelterId, body);
        setSavedShelter(shelter);
        setNotice(`${form.name.trim()} saved.`);
      } else {
        const shelter = await api.createShelter({
          ...body, program_slug: currentProgram?.slug,
        });
        setSavedShelter(shelter);
        setNotice(`${shelter.name} added. Every current organizer can organize it.`);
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
        Only organizers with setup access add or edit shelters.
      </Text>
      <TextField label="Shelter name" value={form.name}
        onChangeText={(v) => set({ name: v })} />
      <TextField label="City" value={form.city} onChangeText={(v) => set({ city: v })} />
      <TextField label="Area" value={form.area} onChangeText={(v) => set({ area: v })} />
      <TextField label="Address" value={form.address}
        onChangeText={(v) => set({ address: v })} />
      <TextField label="Meals needed each service" value={form.meals_needed}
        onChangeText={(v) => set({ meals_needed: v })} keyboardType="number-pad" />
      <TextField label="Latitude (approximate, for nearby grouping)"
        value={form.latitude} onChangeText={(v) => set({ latitude: v })}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. 47.5810 — blank groups by city/area" />
      <TextField label="Longitude (approximate, for nearby grouping)"
        value={form.longitude} onChangeText={(v) => set({ longitude: v })}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. -122.1582" />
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
      <Button title={shelterId ? 'Save' : 'Add shelter'}
        onPress={save} loading={busy} />
      {savedShelter ? (
        <Card>
          <Text style={typography.heading}>Next steps</Text>
          <GenerateSundaysButton shelterId={savedShelter.id}
            shelterName={savedShelter.name} />
          <Button title="Add volunteers" variant="secondary"
            onPress={() => navigation.navigate('Volunteers')} />
          <Button title="Done" variant="ghost"
            onPress={() => navigation.goBack()} />
        </Card>
      ) : (
        <Button title="Back" variant="ghost"
          onPress={() => navigation.goBack()} />
      )}
    </Screen>
  );
}

/** Organizer: volunteer list, add phone-only volunteer, CSV entry. */
export function VolunteersScreen({ route }: {
  route?: { params?: { filter?: 'needs_name' | 'inactive'
    | 'auto_requested' | 'auto_on' | 'organizers' } };
} = {}) {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const members = useAsync(
    () => (slug ? api.programMembers(slug) : Promise.resolve([])), [slug]);
  // Returning from a volunteer detail (soft-remove, rename) must
  // not show the stale list: refetch on focus after first load.
  const membersLoaded = useRef(false);
  useEffect(() => {
    if (members.data) membersLoaded.current = true;
  }, [members.data]);
  useFocusEffect(useCallback(() => {
    if (membersLoaded.current) void members.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]));
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  // No filter tabs (Kamal, Dec 23 2026): top alerts tap into a
  // removable filter chip by the search box.
  const [alertFilter, setAlertFilter] = useState<
    'needs_name' | 'inactive' | 'auto_requested' | 'auto_on'
    | 'organizers' | undefined>(route?.params?.filter);
  const [sortBy, setSortBy] = useState<
    'longest' | 'name' | 'most'>('longest');
  const [mainShelterFilter, setMainShelterFilter] =
    useState<string>('all');
  const [addOpen, setAddOpen] = useState(false);
  useEffect(() => {
    if (route?.params?.filter) setAlertFilter(route.params.filter);
  }, [route?.params?.filter]);
  const allMembers = members.data ?? [];
  const memberName = (m: (typeof allMembers)[number]) =>
    m.family_name ?? m.family?.name;
  const needsNameCount = allMembers.filter(
    (m) => isUnnamed(memberName(m))).length;
  // No scheduled Sunday and none in the last 3 months.
  const isInactive = (m: (typeof allMembers)[number]) => {
    const scheduled = m.fairness?.has_upcoming_accepted_shift
      || m.offered_sunday || m.auto_scheduling?.offered_sunday;
    const days = m.fairness?.days_since_last_served;
    return !scheduled && (days === null || days === undefined
      || days > 90);
  };
  const inactiveCount = allMembers.filter(isInactive).length;
  const mainShelterName = (m: (typeof allMembers)[number]) =>
    mainShelterOf(m.auto_scheduling, m.whatsapp_opt_in, m).name;
  const matchesQuery = (m: (typeof allMembers)[number]) => {
    // Every word must match somewhere (family, member, city,
    // shelter, or phone digits), so "Sharma Priya" and
    // "Priya Bellevue" find the family, not only exact phrases.
    const tokens = query.trim().toLowerCase().split(/\s+/)
      .filter(Boolean);
    if (!tokens.length) return true;
    const fields = [memberName(m), m.family?.city, m.family?.area,
      ...(m.member_names ?? []), mainShelterName(m)]
      .map((value) => (value ?? '').toLowerCase());
    const phones = (m.member_phones ?? [])
      .map((p) => p.replace(/\D/g, ''));
    // A formatted phone ("+1 425 555 0123") is one number, not
    // separate words: match its digits as a whole.
    const allDigits = query.replace(/\D/g, '');
    if (allDigits.length >= 3
      && /^[\d\s+().-]+$/.test(query.trim())) {
      return phones.some((p) => p.includes(allDigits)
        || p.includes(allDigits.replace(/^1(?=\d{10}$)/, '')));
    }
    return tokens.every((token) => {
      const digits = token.replace(/\D/g, '');
      return fields.some((value) => value.includes(token))
        || (digits.length >= 3
          && phones.some((p) => p.includes(digits)));
    });
  };
  const mainShelters = [...new Set(allMembers
    .map(mainShelterName).filter(Boolean))] as string[];
  const visibleMembers = [...allMembers]
    .filter((m) => !alertFilter
      || (alertFilter === 'needs_name' ? isUnnamed(memberName(m))
        : alertFilter === 'inactive' ? isInactive(m)
        : alertFilter === 'auto_requested'
          ? Boolean(m.auto_scheduling_requested)
          : alertFilter === 'auto_on' ? Boolean(m.auto_scheduling_on)
          : Boolean(m.is_organizer)))
    .filter((m) => mainShelterFilter === 'all'
      || mainShelterName(m) === mainShelterFilter)
    .filter(matchesQuery)
    .sort((a, b) => {
      if (sortBy === 'name') {
        return (memberName(a) ?? '').localeCompare(memberName(b) ?? '');
      }
      if (sortBy === 'most') {
        return (b.fairness?.services_last_12m ?? 0)
          - (a.fairness?.services_last_12m ?? 0);
      }
      const da = a.fairness?.days_since_last_served;
      const db = b.fairness?.days_since_last_served;
      return (db ?? Number.MAX_SAFE_INTEGER)
        - (da ?? Number.MAX_SAFE_INTEGER);
    });

  const add = async () => {
    if (!slug) return;
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number with country code.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const added = await api.addProgramMember(slug, {
        phone: phone.trim(),
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
      });
      void added;
      setNotice(name.trim()
        ? `${name.trim()} added. They get a WhatsApp welcome; if they have no account, Sundays and party links reach them on WhatsApp, no app needed.`
        : 'Family added.');
      setName(''); setPhone(''); setEmail('');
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
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label="Add" selected={addOpen}
          onPress={() => setAddOpen(!addOpen)} />
        <Chip label="Share signup link" onPress={() => {
          const url = absoluteSignupUrl(
            currentProgram?.signup_url, slug);
          void shareOrCopy(
            `Join Annalakshmi and cook a meal for a local shelter: ${url}`)
            .then((r) => setNotice(r === 'copied'
              ? 'Signup link copied. Paste it anywhere to share.'
              : r === 'shared' ? 'Signup link shared.'
                : `Copy this signup link: ${url}`));
        }} />
        <Chip label="Upload"
          onPress={() => navigation.navigate('VolunteerImport')} />
      </View>
      {addOpen ? (
        <Card>
          <Text style={typography.heading}>Add a volunteer by phone</Text>
          <Text style={typography.small}>
            With a name, a new phone-only volunteer is created (no
            login account). Without a name, an existing family with
            that phone is added.
          </Text>
          <TextField label="Name (for a new phone-only volunteer)"
            value={name} onChangeText={setName}
            placeholder="e.g. Priya Sharma" />
          <TextField label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            placeholder="+1 425 555 0123" />
          <TextField label="Email (optional)" value={email}
            onChangeText={setEmail} keyboardType="email-address"
            autoCapitalize="none" />
          {notice ? <Notice message={notice} tone="success" /> : null}
          {error ? <Notice message={error} tone="error" /> : null}
          <Button title="Add volunteer" onPress={add} loading={busy} />
        </Card>
      ) : null}
      <Text style={typography.small}>Sort</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {([['longest', 'Longest since serving'], ['name', 'Name'],
          ['most', 'Most in 12 months']] as const).map(([v, label]) => (
          <Chip key={v} label={label} selected={sortBy === v}
            onPress={() => setSortBy(v)} />
        ))}
      </View>
      <Text style={typography.small}>Show</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label="Everyone" selected={!alertFilter}
          onPress={() => setAlertFilter(undefined)} />
        <Chip label="Auto-scheduling on"
          selected={alertFilter === 'auto_on'}
          onPress={() => setAlertFilter('auto_on')} />
        <Chip label="Asked for auto-scheduling"
          selected={alertFilter === 'auto_requested'}
          onPress={() => setAlertFilter('auto_requested')} />
        <Chip label="Organizers" selected={alertFilter === 'organizers'}
          onPress={() => setAlertFilter('organizers')} />
      </View>
      {mainShelters.length ? (<>
        <Text style={typography.small}>Main shelter</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          <Chip label="All main shelters"
            selected={mainShelterFilter === 'all'}
            onPress={() => setMainShelterFilter('all')} />
          {mainShelters.map((name) => (
            <Chip key={name} label={name}
              selected={mainShelterFilter === name}
              onPress={() => setMainShelterFilter(name)} />
          ))}
        </View>
      </>) : null}
      {needsNameCount ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Show ${needsNameCount} volunteers who need a name`}
          onPress={() => { setAlertFilter('needs_name'); setShowAll(false); }}>
          <Notice tone="error"
            message={`⚠ ${needsNameCount} volunteer${needsNameCount === 1 ? ' needs' : 's need'} a name — tap to show`} />
        </Pressable>
      ) : null}
      {inactiveCount ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Show ${inactiveCount} families with no scheduled Sunday and none in the last 3 months`}
          onPress={() => { setAlertFilter('inactive'); setShowAll(false); }}>
          <Notice
            message={`⚠ ${inactiveCount} famil${inactiveCount === 1 ? 'y' : 'ies'}: no Sunday scheduled, none in 3 months — tap to show`} />
        </Pressable>
      ) : null}
      <TextField label="Search volunteers" value={query}
        onChangeText={(value) => { setQuery(value); setShowAll(false); }}
        placeholder="Name, member, phone, main shelter, city"
        autoCapitalize="none" />
      {alertFilter ? (
        <View style={{ flexDirection: 'row' }}>
          <Chip
            label={alertFilter === 'needs_name'
              ? `Needs name (${needsNameCount}) ✕`
              : alertFilter === 'inactive'
                ? `No Sunday in 3 months (${inactiveCount}) ✕`
                : `${alertFilter.replace(/_/g, ' ')} ✕`}
            selected
            onPress={() => { setAlertFilter(undefined); setShowAll(false); }} />
        </View>
      ) : null}
      {members.data ? <Text style={typography.small}>
        {visibleMembers.length} of {allMembers.length} families
      </Text> : null}
      {members.loading ? <Loading />
        : members.error ? <ErrorState message={members.error} onRetry={members.reload} />
        : allMembers.length === 0
          ? (<>
              <EmptyState title="No volunteer families yet"
                message="Share the signup link so families can join themselves, add one below, or upload a list."
                actionTitle="Share signup link"
                onAction={() => {
                  const url = absoluteSignupUrl(
                    currentProgram?.signup_url, slug);
                  void shareOrCopy(
                    `Join Annalakshmi and cook a meal for a local shelter: ${url}`)
                    .then((r) => setNotice(r === 'copied'
                      ? 'Signup link copied — paste it anywhere to share.'
                      : r === 'shared' ? 'Signup link shared.'
                        : `Copy this signup link: ${url}`));
                }} />
              <Button title="Upload volunteers" variant="secondary"
                onPress={() => navigation.navigate('VolunteerImport')} />
            </>)
          : visibleMembers.length === 0
            ? <EmptyState
                title="No volunteers match"
                message="Clear the search or filter to see everyone."
                actionTitle="Clear search and filter"
                onAction={() => { setQuery(''); setAlertFilter(undefined); }} />
            : visibleMembers.slice(0, showAll ? undefined : 50).map((m) => (
            <Pressable key={String(m.id)}
              accessibilityRole="button"
              accessibilityLabel={`Edit ${displayName(m.family_name ?? m.family?.name)} profile`}
              onPress={() => (m.family_id ?? m.family?.id) && navigation.navigate(
                'VolunteerDetail', { familyId: (m.family_id ?? m.family!.id) })}>
              <Card>
                {/* Row shows only: family, member names, days
                    since last Sunday, Sundays in last 12 months,
                    main shelter if any (Kamal, Dec 23 2026). */}
                <Text style={typography.body}>
                  {displayName(m.family_name ?? m.family?.name)} — Edit ›
                </Text>
                {(m.member_names ?? []).length ? (
                  <IconLabel icon="people"
                    label={(m.member_names ?? []).join(', ')} />
                ) : null}
                <View style={{ flexDirection: 'row',
                  flexWrap: 'wrap', gap: 14 }}>
                  <IconLabel icon="time-outline"
                    label={`◷ ${m.fairness?.days_since_last_served !== null
                      && m.fairness?.days_since_last_served !== undefined
                      ? `${m.fairness.days_since_last_served}d ago`
                      : 'never'}`} />
                  <IconLabel icon="restaurant-outline"
                    label={`🍽 ${m.fairness?.services_last_12m
                      ?? m.fairness?.services_12m ?? 0} · 12 mo`} />
                  {mainShelterOf(m.auto_scheduling,
                    m.whatsapp_opt_in, m).name ? (
                    <IconLabel icon="home-outline"
                      label={`⌂ ${mainShelterOf(m.auto_scheduling,
                        m.whatsapp_opt_in, m).name!}`} />
                  ) : null}
                </View>
                <PastCookPhotos photos={m.past_cook_photos} />
              </Card>
            </Pressable>))}
      {!showAll && visibleMembers.length > 50 ? (
        <Button title={`Show all ${visibleMembers.length} shown here`}
          variant="secondary"
          onPress={() => setShowAll(true)} />) : null}
    </Screen>
  );
}

/** Organizer: one volunteer — edit, remove, past/future history. */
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
  const [autoBusy, setAutoBusy] = useState(false);
  const [autoCfg, setAutoCfg] = useState({ gap: '', maxQuarter: '',
    wait: '', cadence: '' });
  const [autoNotice, setAutoNotice] = useState<string | undefined>();
  const [autoError, setAutoError] = useState<string | undefined>();
  // Family members section: one member form at a time
  // ('new' = adding, otherwise the member id being edited).
  const [editingMember, setEditingMember] =
    useState<string | undefined>();
  const [memberForm, setMemberForm] = useState({
    name: '', phone: '', relationship: 'spouse',
    is_primary: false, is_minor: false,
  });
  const [memberBusy, setMemberBusy] = useState(false);
  const [memberNotice, setMemberNotice] =
    useState<string | undefined>();
  const [memberError, setMemberError] =
    useState<string | undefined>();
  // Auto-scheduling needs a main shelter: the picker below is
  // required for the 'auto' choice and its id is sent along.
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const [mainShelter, setMainShelter] = useState<Shelter | undefined>();

  useEffect(() => {
    const d = detail.data;
    if (d) {
      setForm({
        name: d.name ?? '', city: d.city ?? '', area: d.area ?? '',
        contact_email: d.contact_email ?? '',
        primary_name: d.primary_name ?? '', primary_phone: d.primary_phone ?? '',
      });
      const ov = d.auto_scheduling?.config_overrides ?? {};
      const show = (v?: number | null) => (v == null ? '' : String(v));
      setAutoCfg({ gap: show(ov.gap_days),
        maxQuarter: show(ov.max_cooks_per_quarter),
        wait: show(ov.confirmation_wait_days),
        cadence: show(ov.reminder_cadence_days) });
    }
  }, [detail.data]);

  useEffect(() => {
    if (mainShelter || !detail.data || !shelters.data?.length) return;
    const existingId = mainShelterOf(detail.data.auto_scheduling,
      detail.data.whatsapp_opt_in, detail.data).id;
    const existing = shelters.data.find(
      (sh) => String(sh.id) === existingId);
    if (existing) setMainShelter(existing);
  }, [detail.data, shelters.data, mainShelter]);

  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const save = async () => {
    if (!slug) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.updateProgramMember(slug, familyId, {
        name: form.name.trim(), city: form.city.trim(), area: form.area.trim(),
        contact_email: form.contact_email.trim(),
      });
      setNotice('Saved.');
      await detail.reload();
    } catch (e) { setError(errText(e, 'Could not save this volunteer.')); }
    finally { setBusy(false); }
  };
  const remove = async (hard: boolean) => {
    if (!slug) return;
    const ok = await confirmAction(
      hard ? 'Delete volunteer record?' : 'Remove this family?',
      hard
        ? 'Hard delete removes the family record entirely. It is refused if they have service/Sunday history or other program/role ties. The login user, if any, is kept.'
        : 'This removes the family from Annalakshmi volunteering. History is kept and they can be re-added.',
      hard ? 'Delete' : 'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.removeProgramMember(slug, familyId, hard);
      setNotice(hard ? 'Volunteer record deleted.' : 'Family removed.');
      navigation.goBack();
    } catch (e) { setError(errText(e, 'Could not remove this volunteer.')); }
    finally { setBusy(false); }
  };

  const startAddMember = () => {
    setMemberForm({
      name: '', phone: '', relationship: 'spouse',
      is_primary: false, is_minor: false,
    });
    setMemberError(undefined); setMemberNotice(undefined);
    setEditingMember('new');
  };
  const startEditMember = (m: SupervisorFamilyMember) => {
    setMemberForm({
      name: m.name, phone: m.phone,
      relationship: m.relationship || 'other',
      is_primary: m.is_primary, is_minor: m.is_minor,
    });
    setMemberError(undefined); setMemberNotice(undefined);
    setEditingMember(String(m.id));
  };
  const saveMember = async () => {
    if (!slug || !editingMember) return;
    if (!memberForm.name.trim()) {
      setMemberError('Enter the family member\'s name.');
      return;
    }
    if (memberForm.is_minor && memberForm.phone.trim()) {
      setMemberError('Children under 18 are kept private, so no '
        + 'phone number is stored for them. Clear the number '
        + 'or untick Child under 18.');
      return;
    }
    setMemberBusy(true);
    setMemberError(undefined); setMemberNotice(undefined);
    const body = {
      name: memberForm.name.trim(),
      relationship: memberForm.relationship,
      phone: memberForm.phone.trim(),
      is_primary: memberForm.is_primary,
      is_minor_override: memberForm.is_minor ? true : null,
    };
    try {
      if (editingMember === 'new') {
        await api.addProgramFamilyMember(slug, familyId, body);
        setMemberNotice(`${body.name} added to the family. `
          + 'No WhatsApp message was sent.');
      } else {
        await api.updateProgramFamilyMember(
          slug, familyId, editingMember, body);
        setMemberNotice(`${body.name} updated.`);
      }
      setEditingMember(undefined);
      await detail.reload();
    } catch (e) {
      setMemberError(errText(e,
        'Family member was not saved. Nothing was changed.'));
    } finally { setMemberBusy(false); }
  };
  const removeMember = async (m: SupervisorFamilyMember) => {
    if (!slug) return;
    const ok = await confirmAction(
      `Remove ${m.name} from this family?`,
      'They will no longer be listed as a family member. '
      + 'The family\'s Sunday history stays with the family.',
      'Remove member');
    if (!ok) return;
    setMemberBusy(true);
    setMemberError(undefined); setMemberNotice(undefined);
    try {
      await api.removeProgramFamilyMember(slug, familyId, m.id);
      setMemberNotice(`${m.name} removed from the family.`);
      if (editingMember === String(m.id)) {
        setEditingMember(undefined);
      }
      await detail.reload();
    } catch (e) {
      setMemberError(errText(e,
        'Family member was not removed. Nothing was changed.'));
    } finally { setMemberBusy(false); }
  };
  /** Organizer only: this whole screen is organizer-only, and the
   * backend 404s promote/demote for everyone else. */
  const toggleOrganizer = async (m: SupervisorFamilyMember) => {
    if (!slug) return;
    const promote = !m.is_organizer;
    const ok = await confirmAction(
      promote ? `Make ${m.name} an organizer?`
        : `Remove organizer access for ${m.name}?`,
      promote
        ? 'Signing in from this number will show the organizer '
          + 'view for all shelters. No WhatsApp message is sent.'
        : 'This removes all organizer access for this number: '
          + 'setup access and every shelter. The family and its '
          + 'Sunday history stay as they are.',
      promote ? 'Make organizer' : 'Remove access');
    if (!ok) return;
    setMemberBusy(true);
    setMemberError(undefined); setMemberNotice(undefined);
    try {
      await api.setProgramFamilyMemberOrganizer(
        slug, familyId, m.id, promote ? 'promote' : 'demote');
      setMemberNotice(promote
        ? `${m.name} is now an organizer.`
        : `${m.name} is now volunteer only.`);
      await detail.reload();
    } catch (e) {
      setMemberError(errText(e,
        'Organizer access was not changed. Nothing was changed.'));
    } finally { setMemberBusy(false); }
  };


  const saveAutoConfig = async () => {
    if (!slug) return;
    const parse = (v: string) => {
      if (!v.trim()) return null;
      const n = Number(v);
      if (!Number.isInteger(n) || n < 0 || n > 365) {
        throw new Error('Numbers must be whole, 0 to 365, or blank.');
      }
      return n;
    };
    setAutoBusy(true); setAutoError(undefined); setAutoNotice(undefined);
    try {
      await api.setFamilyAutoConfig(slug, familyId, {
        gap_days: parse(autoCfg.gap),
        max_cooks_per_quarter: parse(autoCfg.maxQuarter),
        confirmation_wait_days: parse(autoCfg.wait),
        reminder_cadence_days: parse(autoCfg.cadence),
      });
      setAutoNotice('Family numbers saved.');
      await detail.reload();
    } catch (e) {
      setAutoError(errText(e, 'Family numbers were not saved.'));
    } finally { setAutoBusy(false); }
  };

  /** Explicit organizer switch for auto-scheduling (off by
   * default). Turning on requires picking the main shelter first
   * and confirming a summary; turning off keeps manual picking. */
  const toggleAutoScheduling = async (turnOn: boolean) => {
    if (!slug) return;
    const familyName = detail.data?.name ?? 'this family';
    const existingMain = mainShelterOf(
      detail.data?.auto_scheduling, detail.data?.whatsapp_opt_in,
      detail.data);
    const shelter = mainShelter
      ?? (shelters.data ?? []).find(
        (sh) => String(sh.id) === existingMain.id);
    if (turnOn && !shelter) {
      setAutoError('Pick the main shelter first — Sundays there '
        + 'are the ones offered automatically.');
      return;
    }
    const lastParty = lastSuccessfulCookingPartyDate({
      serviceRecords: history.data?.service_records,
      pastOffers: history.data?.past_shifts,
      fallback: detail.data?.last_successful_cooking_party_date
        ?? detail.data?.whatsapp_opt_in
          ?.last_successful_cooking_party_date,
    });
    const eligibleFrom = autoSchedulingEligibleFrom({
      info: detail.data?.auto_scheduling
        ?? detail.data?.whatsapp_opt_in,
      lastCookingPartyDate: lastParty,
    });
    const ok = await confirmAction(
      turnOn ? 'Turn on auto-scheduling?' : 'Turn off auto-scheduling?',
      turnOn
        ? `Family: ${familyName}\n`
          + `Main shelter: ${shelter?.name}\n\n`
          + 'Sundays at the main shelter may be offered to this '
          + 'family automatically on WhatsApp, starting with the '
          + 'next open Sunday. Nearby shelters that still need a '
          + 'family that Sunday are grouped into the same cooking '
          + 'party when they accept.\n'
          + (eligibleFrom
            && eligibleFrom > new Date().toISOString().slice(0, 10)
            ? `No offer before ${formatDate(eligibleFrom)} — one `
              + 'week after their last successful cooking party.\n'
            : 'No offer goes out before one week after their '
              + 'last successful cooking party.\n')
          + 'Nothing is booked without their reply. You can turn '
          + 'this off any time.'
        : `Family: ${familyName}\n`
          + `Main shelter: ${shelter?.name ?? existingMain.name
            ?? 'not set'}\n\n`
          + 'No Sundays will be offered automatically. They can '
          + 'still pick Sundays themselves and will still get '
          + 'confirmations and reminders for Sundays they chose. '
          + 'You can turn auto-scheduling back on any time.',
      turnOn ? 'Turn on' : 'Turn off');
    if (!ok) return;
    setAutoBusy(true); setAutoError(undefined); setAutoNotice(undefined);
    try {
      const result = await api.recordWhatsAppOptIn(
        slug, familyId, turnOn ? 'auto' : 'manual_only',
        turnOn
          ? `Organizer turned on auto-scheduling in the app `
            + `(main shelter: ${shelter?.name}).`
          : 'Organizer turned off auto-scheduling in the app.',
        shelter?.id ?? existingMain.id);
      const offered = offeredSundayOf(
        result.auto_scheduling, result, result.whatsapp_opt_in);
      const reason = ({
        already_accepted: 'They already hold an upcoming Sunday '
          + 'at the main shelter.',
        no_open_sunday: 'There is no open Sunday at the main '
          + 'shelter to offer yet.',
        no_open_sunday_on_or_after_eligibility_date:
          'Open Sundays fall inside the one-week wait, so none '
          + 'was offered yet.',
        unknown: 'WhatsApp agreement is still unknown, so no '
          + 'Sunday message can be sent yet.',
        opted_out: 'They have opted out of WhatsApp messages, so '
          + 'no Sunday was offered.',
        membership_not_active: 'Their membership is not active, '
          + 'so no Sunday was offered.',
        no_adult_contact: 'No adult contact number is on file, '
          + 'so no Sunday was offered.',
        minor_no_adult_contact: 'No adult contact number is on '
          + 'file, so no Sunday was offered.',
      } as Record<string, string>)[result.offer_reason ?? ''];
      setAutoNotice(turnOn
        ? `Auto-scheduling is on for ${familyName} `
          + `(main shelter: ${result.main_shelter_name
            ?? shelter?.name}).`
          + (offered
            ? ` Offered Sunday: ${offeredSundayText(offered)}.`
            : ` No Sunday offered yet.${reason ? ` ${reason}` : ''}`)
        : `Auto-scheduling is off for ${familyName}. `
          + 'They can still pick Sundays themselves.');
      await detail.reload();
    } catch (e) {
      setAutoError(errText(e,
        'Auto-scheduling was not changed. Nothing was changed.'));
    } finally { setAutoBusy(false); }
  };

  if (detail.loading) return <Screen><Loading /></Screen>;
  if (detail.error) {
    return <Screen><ErrorState message={detail.error} onRetry={detail.reload} /></Screen>;
  }
  const counts = history.data?.counts;
  const optIn = detail.data?.whatsapp_opt_in;
  const autoOn = schedulingModeOf(optIn) === 'auto';
  const autoMain = mainShelterOf(
    detail.data?.auto_scheduling, optIn, detail.data);
  const autoMainName = autoMain.name
    ?? (autoMain.id
      ? (shelters.data ?? []).find(
        (sh) => String(sh.id) === autoMain.id)?.name
      : undefined);
  const autoOffered = offeredSundayOf(
    detail.data?.auto_scheduling, optIn, detail.data);
  const autoLastParty = lastSuccessfulCookingPartyDate({
    serviceRecords: history.data?.service_records,
    pastOffers: history.data?.past_shifts,
    fallback: detail.data?.last_successful_cooking_party_date
      ?? optIn?.last_successful_cooking_party_date,
  });
  const autoEligibleFrom = autoSchedulingEligibleFrom({
    info: detail.data?.auto_scheduling ?? optIn,
    lastCookingPartyDate: autoLastParty,
  });
  return (
    <Screen>
      <Text style={typography.title}>{detail.data?.name ?? 'Volunteer'}</Text>
      <Text style={typography.small}>
        {detail.data?.membership_status ? statusLabel(detail.data.membership_status) : ''}
        {joinedViaLabel(detail.data?.joined_via) ? ` · ${joinedViaLabel(detail.data?.joined_via)}` : ''}
        {detail.data?.member_count ? ` · ${detail.data.member_count} members` : ''}
      </Text>
      <PastCookPhotos photos={detail.data?.past_cook_photos} size={96} />
      <Card>
        <Text style={typography.heading}>Family details</Text>
        <TextField label="Family name" value={form.name}
          onChangeText={(v) => set({ name: v })} />
        <TextField label="Contact email" value={form.contact_email}
          onChangeText={(v) => set({ contact_email: v })}
          keyboardType="email-address" autoCapitalize="none" />
        <TextField label="City" value={form.city}
          onChangeText={(v) => set({ city: v })} />
        <TextField label="Area" value={form.area}
          onChangeText={(v) => set({ area: v })} />
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        <Button title="Save" onPress={save}
          loading={busy} />
      </Card>
      <Card>
        <Text style={typography.heading}>Family members</Text>
        <Text style={typography.small}>
          Names, mobile numbers and relationships for this
          family. One number belongs to exactly one family.
          Adding a member sends no WhatsApp message.
        </Text>
        {(detail.data?.members ?? []).length === 0 ? (
          <Text style={typography.body}>
            No family members on record yet. Add the first
            member below.
          </Text>
        ) : (detail.data?.members ?? []).map((m) => (
          <View key={String(m.id)} style={{ gap: 4 }}>
            <Text style={typography.body}>
              {m.name}
              {m.is_primary ? ' · Primary contact' : ''}
              {m.is_minor ? ' · Child under 18' : ''}
              {m.is_organizer ? ' · Organizer' : ''}
            </Text>
            <Text style={typography.small}>
              {statusLabel(m.relationship)}
              {m.phone ? ` · ${m.phone}` : ' · No number'}
              {m.phone
                ? (m.phone_verified
                  ? ' · Number verified'
                  : ' · Number not verified yet') : ''}
              {m.has_login ? ' · Signs in with this number' : ''}
            </Text>
            <View style={{ flexDirection: 'row',
              flexWrap: 'wrap', gap: 8 }}>
              <Button title={`Edit ${m.name}`} variant="secondary"
                disabled={memberBusy}
                onPress={() => startEditMember(m)} />
              <Button title={`Remove ${m.name}`} variant="ghost"
                disabled={memberBusy || m.is_primary}
                onPress={() => void removeMember(m)} />
              {m.phone && !m.is_minor ? (
                <Button
                  title={m.is_organizer
                    ? `Demote ${m.name} to volunteer`
                    : `Promote ${m.name} to organizer`}
                  variant="secondary"
                  disabled={memberBusy}
                  onPress={() => void toggleOrganizer(m)} />
              ) : null}
            </View>
            {m.is_primary ? (
              <Text style={typography.small}>
                Primary contact cannot be removed. Make another
                member primary first.
              </Text>
            ) : null}
          </View>
        ))}
        {memberNotice
          ? <Notice message={memberNotice} tone="success" /> : null}
        {memberError
          ? <Notice message={memberError} tone="error" /> : null}
        {editingMember ? (
          <>
            <Text style={typography.body}>
              {editingMember === 'new'
                ? 'Add a family member' : 'Edit family member'}
            </Text>
            <TextField label="Name" value={memberForm.name}
              onChangeText={(v) => setMemberForm(
                (f) => ({ ...f, name: v }))}
              placeholder="e.g. Rohan Sharma" />
            <Text style={typography.body}>Relationship</Text>
            <View style={{ flexDirection: 'row',
              flexWrap: 'wrap', gap: 8 }}>
              {([
                ['self', 'Self'], ['spouse', 'Spouse'],
                ['child', 'Child'], ['parent', 'Parent'],
                ['sibling', 'Sibling'], ['other', 'Other'],
              ] as [string, string][]).map(([value, label]) => (
                <Chip key={value} label={label}
                  selected={memberForm.relationship === value}
                  onPress={() => setMemberForm(
                    (f) => ({ ...f, relationship: value }))} />
              ))}
            </View>
            <ToggleRow label="Child under 18"
              description={memberForm.is_minor
                ? 'On: child. No phone number is stored, they cannot sign in, and they are never messaged or shown publicly.'
                : 'Off: adult. A phone number can be added so they can sign in and get WhatsApp messages.'}
              value={memberForm.is_minor}
              onChange={(v) => setMemberForm(
                (f) => ({ ...f, is_minor: v,
                  phone: v ? '' : f.phone,
                  is_primary: v ? false : f.is_primary }))} />
            {memberForm.is_minor ? (
              <Text style={typography.small}>
                Child under 18 is on. No phone or login for this
                member. Turn it off only for an adult.
              </Text>
            ) : null}
            {!memberForm.is_minor ? (
              <TextField label="Mobile / WhatsApp number (optional)"
                value={memberForm.phone}
                onChangeText={(v) => setMemberForm(
                  (f) => ({ ...f, phone: v }))}
                keyboardType="phone-pad"
                placeholder="+1 425 555 0123" />
            ) : null}
            {!memberForm.is_minor ? (
            <CheckboxRow label="Primary contact"
              description="The main contact for this family. Making this member primary replaces the current primary contact."
              value={memberForm.is_primary}
              onChange={(v) => setMemberForm(
                (f) => ({ ...f, is_primary: v }))} />
            ) : null}
            <Button title="Save"
              loading={memberBusy}
              onPress={() => void saveMember()} />
            <Button title="Cancel" variant="ghost"
              disabled={memberBusy}
              onPress={() => setEditingMember(undefined)} />
          </>
        ) : (
          <Button title="Add family member"
            onPress={startAddMember} />
        )}
      </Card>
      <Card>
        <Text style={typography.heading}>Auto-scheduling</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8,
          alignItems: 'center' }}>
          <Chip label={autoOn ? 'On' : 'Off'} selected={autoOn} />
          <Text style={typography.body}>
            {autoOn
              ? 'Sundays may be offered automatically.'
              : 'Off by default — no Sundays are offered '
                + 'automatically.'}
          </Text>
        </View>
        <Text style={typography.body}>
          Main shelter: {autoMainName ?? 'not set'}
        </Text>
        {(detail.data?.auto_scheduling?.auto_scheduling_requested
          || optIn?.auto_scheduling_requested) && !autoOn ? (
          <Notice message="This family asked to turn on auto-scheduling. Pick their main shelter below and turn it on." />
        ) : null}
        {autoOn ? (
          <>
            {autoOffered ? (
              <Text style={typography.body}>
                Offered Sunday: {offeredSundayText(autoOffered)} —
                waiting for the family&apos;s reply.
              </Text>
            ) : (
              <Text style={typography.small}>
                No Sunday offered yet.
              </Text>
            )}
            <Text style={typography.small}>
              {eligibilityText({
                eligibleFrom: autoEligibleFrom,
                lastCookingPartyDate: autoLastParty,
                subject: detail.data?.name ?? 'this family',
              })}
            </Text>
            <Text style={typography.small}>
              To change the main shelter, turn auto-scheduling
              off, pick the new main shelter, and turn it back on.
            </Text>
            {autoNotice ? <Notice message={autoNotice} tone="success" /> : null}
            {autoError ? <Notice message={autoError} tone="error" /> : null}
            <Button title="Turn off auto-scheduling" variant="secondary"
              loading={autoBusy}
              onPress={() => void toggleAutoScheduling(false)} />
          </>
        ) : (
          <>
            <Text style={typography.small}>
              The family can also turn this on or off
              themselves once a main shelter is set. Pick their
              main shelter first — Sundays there are the ones
              offered automatically, with nearby shelters
              grouped into the same cooking party. They can
              still pick Sundays themselves either way.
            </Text>
            <Text style={typography.body}>
              Main shelter (pick before turning on)
            </Text>
            {shelters.loading ? <Loading />
              : shelters.error
                ? <ErrorState message={shelters.error}
                    onRetry={shelters.reload} />
                : (shelters.data ?? []).length === 0
                  ? <Text style={typography.small}>
                      No shelters yet. Add a shelter first, then
                      turn on auto-scheduling.
                    </Text>
                  : (
                    <ShelterPicker shelters={shelters.data ?? []}
                      selectedId={mainShelter?.id ?? autoMain.id}
                      onSelect={(sh) => {
                        setMainShelter(sh);
                        setAutoError(undefined);
                      }} />
                  )}
            <Text style={typography.small}>
              {mainShelter
                ? `Selected main shelter: ${mainShelter.name}`
                  + (mainShelter.city ? `, ${mainShelter.city}` : '')
                : autoMainName
                  ? `Main shelter on record: ${autoMainName}. `
                    + 'Pick a different shelter above to change it '
                    + 'when you turn auto-scheduling on.'
                  : 'No main shelter picked yet.'}
            </Text>
            {autoNotice ? <Notice message={autoNotice} tone="success" /> : null}
            {autoError ? <Notice message={autoError} tone="error" /> : null}
            <Button title="Turn on auto-scheduling"
              disabled={!mainShelter && !autoMain.id}
              loading={autoBusy}
              onPress={() => void toggleAutoScheduling(true)} />
          </>
        )}
        <Text style={typography.body}>This family only (blank = program default)</Text>
        <TextField label="Gap after a cook (days)" value={autoCfg.gap}
          keyboardType="number-pad"
          onChangeText={(v) => setAutoCfg((a) => ({ ...a, gap: v }))} />
        <TextField label="Max cooks per quarter (0 = no limit)"
          value={autoCfg.maxQuarter} keyboardType="number-pad"
          onChangeText={(v) => setAutoCfg((a) => ({ ...a, maxQuarter: v }))} />
        <TextField label="Wait for reply (days)" value={autoCfg.wait}
          keyboardType="number-pad"
          onChangeText={(v) => setAutoCfg((a) => ({ ...a, wait: v }))} />
        <TextField label="Remind every (days, 0 = never)"
          value={autoCfg.cadence} keyboardType="number-pad"
          onChangeText={(v) => setAutoCfg((a) => ({ ...a, cadence: v }))} />
        <Button title="Save" variant="secondary" loading={autoBusy}
          onPress={() => void saveAutoConfig()} />
      </Card>
      <Text style={typography.heading}>Sunday history</Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : (
          <>
            {counts ? (
              <Text style={typography.small}>
                {counts.upcoming} upcoming · {counts.past} past ·{' '}
                {counts.service_records} service records · {counts.meals_served} meals
              </Text>
            ) : null}
            <Text style={typography.body}>Upcoming</Text>
            {(history.data?.upcoming_shifts ?? []).length === 0
              ? <Text style={typography.small}>No upcoming Sundays.</Text>
              : groupOffers(history.data!.upcoming_shifts).map((group) => (
                <Card key={group.key}>
                  <Text style={typography.body}>
                    {formatDate(group.date)}
                    {group.shelterNames.length
                      ? ` · ${group.shelterNames.join(' + ')}` : ''}
                    {group.totalMeals ? ` · ${group.totalMeals} meals` : ''}
                  </Text>
                  <Text style={typography.small}>
                    {[...group.roles.map((role) => roleLabel(role)),
                      ...group.statuses.map((status) => statusLabel(status))]
                      .filter(Boolean).join(' · ')}
                  </Text>
                </Card>))}
            <Text style={typography.body}>Past</Text>
            {(history.data?.past_shifts ?? []).length === 0
              ? <Text style={typography.small}>No past Sundays yet.</Text>
              : groupOffers(history.data!.past_shifts).map((group) => (
                <Card key={group.key}>
                  <Text style={typography.body}>
                    {formatDate(group.date)}
                    {group.shelterNames.length
                      ? ` · ${group.shelterNames.join(' + ')}` : ''}
                    {group.totalMeals ? ` · ${group.totalMeals} meals` : ''}
                  </Text>
                  <Text style={typography.small}>
                    {[...group.roles.map((role) => roleLabel(role)),
                      ...group.statuses.map((status) => statusLabel(status))]
                      .filter(Boolean).join(' · ')}
                  </Text>
                </Card>))}
            {(history.data?.service_records ?? []).length ? (
              <>
                <Text style={typography.body}>Sundays served</Text>
                {groupServiceRecords(history.data!.service_records).map((group) => (
                  <Card key={group.key}>
                    <Text style={typography.body}>
                      {formatDate(group.date)}
                      {group.shelterNames.length
                        ? ` · ${group.shelterNames.join(' + ')}` : ''}
                      {group.kind ? ` · ${statusLabel(group.kind)}` : ''}
                      {group.mealsServed ? ` · ${group.mealsServed} meals` : ''}
                    </Text>
                    {group.recordCount > 1 ? (
                      <Text style={typography.small}>
                        {group.recordCount} services that day, meals combined.
                      </Text>
                    ) : null}
                  </Card>))}
              </>
            ) : null}
          </>
        )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Remove family" variant="danger" disabled={busy}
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

/** Organizer: CSV upload — paste or pick a file, preview, confirm.
 * Duplicate phones wait for merge review; each added volunteer gets
 * the WhatsApp welcome (their opt-in notice) in staged groups. */
export function VolunteerImportScreen() {
  const navigation = useNav();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const [csv, setCsv] = useState('');
  const [preview, setPreview] = useState<ImportPreview | undefined>();
  const [result, setResult] = useState<ImportConfirm | undefined>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();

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
      const next = await api.importVolunteersPreview(slug, csv);
      setPreview(next);
    } catch (e) { setError(errText(e, 'Preview failed. Nothing was written.')); }
    finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!slug || !preview) return;
    const ok = await confirmAction(
      'Confirm volunteer upload?',
      `${preview.summary.create} new phone-only volunteers will be created. `
      + `${preview.summary.duplicate_review} duplicate-phone rows will be `
      + 'queued for merge review (not skipped, not merged). '
      + `${preview.summary.error} error rows will not be created. `
      + 'Each added volunteer gets a WhatsApp welcome '
      + '(reply YES to stay, MANUAL for manual-only, LEAVE or '
      + 'STOP to opt out), sent in staged groups: the first '
      + 'batch sends, then sending pauses for your review.',
      'Confirm upload');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      setResult(await api.importVolunteersConfirm(slug, csv));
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
    </View>
  );

  return (
    <Screen>
      <Text style={typography.title}>Upload volunteers</Text>
      <Text style={typography.body}>
        CSV columns: name, phone, email (optional), shelter (optional —
        shelter name or code in this program; also maps them to it),
        date_of_birth / date of birth (optional, stored unverified
        until the person confirms their own details). New volunteers
        are phone-only: no account is created. Each gets a WhatsApp
        welcome and can reply LEAVE or STOP to opt out.
      </Text>
      <Button title="Pick a CSV file" variant="secondary" onPress={pickFile} />
      <TextField label="…or paste CSV here" value={csv} onChangeText={(v) => {
        setCsv(v); setPreview(undefined); setResult(undefined);
      }} multiline autoCapitalize="none"
        placeholder={'name,phone,email,shelter\nPriya Sharma,+14255550123,priya@example.com,Sophia\'s Way'} />
      {notice ? <Notice message={notice} /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Preview (writes nothing)" variant="secondary"
        onPress={runPreview} loading={busy} />
      {preview ? (
        <Card>
          <Text style={typography.heading}>Preview</Text>
          <Text style={typography.body}>
            {preview.summary.total} rows: {preview.summary.create} create,{' '}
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
            errors of {result.summary.total} rows.
          </Text>
          {result.created.map(rowLine)}
          {result.queued.map(rowLine)}
          {result.errors.map(rowLine)}
          {result.summary.queued > 0 ? (
            <Button title="Review duplicate phones" variant="secondary"
              onPress={() => navigation.navigate('DuplicateReviews')} />
          ) : null}
          <Text style={typography.heading}>Welcome message group</Text>
          {result.whatsapp_send_batch ? (
            <>
              <BatchSummary batch={result.whatsapp_send_batch} />
              <Text style={typography.small}>
                Only the first welcome message group has sent. Review replies and
                opt-outs before continuing — the next batch never
                auto-sends.
              </Text>
              <Button title="Review welcome message group" variant="secondary"
                onPress={() => navigation.navigate('WhatsAppTrialBatches')} />
            </>
          ) : (
            <Text style={typography.body}>
              No welcome message group was started for this upload (for
              example, welcomes were already sent, or a batch is
              already awaiting your
              review).
            </Text>
          )}
        </Card>
      ) : null}
    </Screen>
  );
}

/** Organizers list. Appoint/remove is global-admin only. */
export function SupervisorsScreen() {
  const navigation = useNav();
  const { currentProgram, isAdmin } = useAuth();
  const shelters = useAsync(
    () => (currentProgram?.slug
      ? api.shelters(currentProgram.slug) : Promise.resolve([])),
    [currentProgram?.slug]);
  const slug = currentProgram?.slug;
  const supervisors = useAsync(
    () => (slug ? api.programSupervisors(slug) : Promise.resolve([])), [slug]);
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const add = async () => {
    if (!slug) return;
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.addProgramSupervisor(slug, phone.trim(), name.trim() || undefined);
      setNotice('Organizer appointed. No volunteer profile was created for them.');
      setPhone(''); setName('');
      await supervisors.reload();
    } catch (e) { setError(errText(e, 'Could not appoint that organizer.')); }
    finally { setBusy(false); }
  };
  const remove = async (userId: Id, label: string) => {
    if (!slug) return;
    const ok = await confirmAction('Remove organizer?',
      `${label} will lose all organizer access: setup access and every shelter. Other organizers keep working.`,
      'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try { await api.removeProgramSupervisor(slug, userId); await supervisors.reload(); }
    catch (e) { setError(errText(e, 'Could not remove that organizer.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Organizers</Text>
      <TextField label="Search organizers" value={query} onChangeText={setQuery}
        placeholder="Type a name" autoCapitalize="none" />
      {supervisors.loading ? <Loading />
        : supervisors.error ? <ErrorState message={supervisors.error} onRetry={supervisors.reload} />
        : (supervisors.data ?? []).length === 0
          ? <EmptyState title="No organizers listed"
              message="Next: appoint an organizer below by phone." />
          : (supervisors.data ?? []).filter(s => !query.trim() || (s.user_name ?? '').toLowerCase().includes(query.trim().toLowerCase())).map(s => (
            <Card key={String(s.id)}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                <Avatar name={s.user_name || 'Organizer'} />
                <View>
                  <Text style={typography.body}>{s.user_name || 'Organizer'}</Text>
                  <Text style={typography.small}>Organizer with setup access, all shelters{s.is_active === false ? ' · inactive' : ''}</Text>
                </View>
              </View>
              {isAdmin && s.is_active !== false ? (
                <Button title="Remove organizer" variant="danger" disabled={busy}
                  onPress={() => void remove(s.user, s.user_name || s.user_phone || 'This organizer')} />
              ) : null}
            </Card>))}
      {isAdmin ? (
        <Card>
          <Text style={typography.heading}>Appoint an organizer with setup access (admin)</Text>
          <TextField label="Name" value={name} onChangeText={setName} />
          <TextField label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            hint="Creates a login only if needed — never a family/volunteer profile." />
          <Button title="Appoint organizer" onPress={add} loading={busy} />
        </Card>
      ) : (
        <Notice message="You can view organizers here. Ask a global admin to appoint or remove one." />
      )}
      <Card>
        <Text style={typography.heading}>Organizers by shelter</Text>
        {(shelters.data ?? []).map(s => (
          <ListRow icon="home" key={String(s.id)} title={s.name}
            subtitle="Organizers"
            onPress={() => navigation.navigate('Coordinators',
              { shelterId: s.id, shelterName: s.name })} />
        ))}
      </Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}

/** Organizers of one shelter (multiple allowed). Organizer adds/removes. */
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
      setNotice('Organizer appointed for this shelter. No volunteer profile was created.');
      setPhone(''); setName('');
      await coordinators.reload();
    } catch (e) { setError(errText(e, 'Could not appoint that organizer.')); }
    finally { setBusy(false); }
  };
  const remove = async (userId: Id, label: string) => {
    const ok = await confirmAction('Remove organizer?',
      `${label} will lose all organizer access: setup access and every shelter, not just this one. Other organizers keep working.`,
      'Remove');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try { await api.removeShelterCoordinator(shelterId, userId); await coordinators.reload(); }
    catch (e) { setError(errText(e, 'Could not remove that organizer.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Organizers</Text>
      {shelterName ? <Text style={typography.body}>
        Organizers for {shelterName}. Removing one here removes
        all their organizer access, for every shelter.
      </Text> : null}
      {coordinators.loading ? <Loading />
        : coordinators.error ? <ErrorState message={coordinators.error} onRetry={coordinators.reload} />
        : (coordinators.data ?? []).length === 0
          ? <EmptyState title="No organizers yet"
              message={isSupervisor ? 'Appoint one below by phone.' : 'Ask an organizer with setup access to appoint one.'} />
          : (coordinators.data ?? []).map((c) => (
            <Card key={String(c.id)}>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                <Avatar name={c.user_name || 'Organizer'} />
                <View>
                  <Text style={typography.body}>{c.user_name || 'Organizer'}</Text>
                  <Text style={typography.small}>
                    Organizer for this shelter{c.is_active === false ? ' · inactive' : ''}
                  </Text>
                </View>
              </View>
              {isSupervisor && c.is_active !== false ? (
                <Button title="Remove organizer" variant="danger" disabled={busy}
                  onPress={() => void remove(c.user, c.user_name || c.user_phone || 'This organizer')} />
              ) : null}
            </Card>))}
      {isSupervisor ? (
        <Card>
          <Text style={typography.heading}>Appoint an organizer</Text>
          <TextField label="Name" value={name} onChangeText={setName} />
          <TextField label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            hint="Creates a login only if needed — never a family/volunteer profile." />
          <Button title="Appoint organizer" onPress={add} loading={busy} />
        </Card>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}
