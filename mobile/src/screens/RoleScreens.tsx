import { MemberAgeQuestion } from './MemberAgeQuestion';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { displayName, isUnnamed } from '../utils/displayName';
import { Image, Platform, Pressable, ScrollView, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as DocumentPicker from 'expo-document-picker';
import * as FileSystem from 'expo-file-system';
import { api, ApiError, IS_SIMULATION_ENV } from '../api/client';
import type {
  ClaimEvent, DuplicatePhoneReview, FamilyMergeResult, Id,
  ImportConfirm, ImportPreview, OrphanCleanupResult, PastCookPhoto,
  Shelter, SupervisorFamilyMember, WhatsAppSendBatch,
} from '../api/types';
import {
  ClaimEventCard, DuplicateReviewCard, WelcomeBatchCard,
} from './GuardrailScreens';
import {
  autoSchedulingEligibleFrom, BatchSummary, eligibilityText,
  lastSuccessfulCookingPartyDate, mappedShelterNamesOf,
  offeredSignupOf, offeredSignupText, schedulingModeOf,
} from '../components/guardrails';
import { NearbyShelterPicker } from '../components/NearbyShelterPicker';
import {
  addedFamiliesText, mappedNamesFromResponse,
  missingCoordinatesText, nearbyMappingNote, nearbyShelters,
} from '../utils/nearbyShelters';
import {
  AppIcon, Avatar, Button, Card, CheckboxRow, Chip, confirmAction, EmptyState, ErrorState, IconLabel, ListRow,
  Loading, LogoHeader, Notice, Screen, ScreenHeader, TextField, TextLink, ToggleRow,
} from '../components/ui';
import { GenerateSignupsButton } from '../components/GenerateSundays';
import { FamilyAvatar } from '../components/ProfilePicture';
import { HistorySignupCard } from '../components/HistorySignupCard';
import { roleSummary, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type {
  MainStackParamList, VolunteerFilter,
} from '../navigation/types';
import { colors, radius, spacing, typography } from '../theme';
import { formatDate, looksLikePhone } from '../utils/format';
import {
  groupOffers, HOW_SERVICE_IS_COUNTED, mergePastHistory,
} from '../utils/historyGroups';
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
  // legacy shelter slug in a signup link is ignored. Families
  // select a nearby shelter later for automatic offers.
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
        that number brings back your past Signups.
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
            <TextField required label="Family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family"
              hint="Your real family name, for thank-you posts. Your family serves as one unit; members can be added later." />
            <TextField required label="Your name" value={yourName}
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

/** Manage tab: organizer work queues only. Signups live in the
 * Signups tab (Add/Generate in its + sheet); Home attention lines
 * deep-link the same queues. No tiles duplicating the rows. */
export function ManageHubScreen() {
  const navigation = useNav();
  const { currentProgram, isSupervisor, isCoordinator, isOrganizer } =
    useAuth();
  const slug = currentProgram?.slug;
  const waiting = useAsync(async () => {
    if (!slug) return undefined;
    return (await api.homeSummary(slug)).attention ?? undefined;
  }, [slug]);
  const att = waiting.data;
  if (!currentProgram) {
    return <Screen><EmptyState title="Choose where you serve first"
      message="Pick your group, then Manage appears here."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  if (!isSupervisor && !isCoordinator && !isOrganizer) {
    return <Screen><EmptyState title="Organizers only"
      message="Manage holds the organizer work queues for your program." /></Screen>;
  }
  return (
    <Screen>
      <ScreenHeader eyebrow="Organizer home" title="Manage"
        subtitle={`${currentProgram.brand_name ?? currentProgram.name} · ${roleSummary(currentProgram)}`} />
      <ListRow tone="purple" icon="people" title="Volunteers"
        subtitle="Families, cleanup filters, volunteer invitations"
        badgeCount={(att?.auto_scheduling_requests ?? 0)
          + (att?.needs_name ?? 0)
          + (att?.duplicate_reviews_open ?? 0)
          + (att?.claim_conflicts_open ?? 0)
          + (att?.welcome_waiting ?? 0)}
        onPress={() => navigation.navigate('Volunteers')} />
      <ListRow tone="gold" icon="heart" title="Thank-you posts"
        subtitle="Ready to post, needs pics/details, drafts to approve"
        badgeCount={att?.ready_for_post ?? 0}
        onPress={() => navigation.navigate('RecognitionQueue')} />
      <ListRow tone="purple" icon="home" title="Shelters"
        subtitle="Needs attention, on track and closed shelters"
        onPress={() => navigation.navigate('ShelterIssues')} />
      <ListRow tone="green" icon="pulse" title="Health & usage"
        subtitle="Crashes, invites, Signup fill, delivery"
        onPress={() => navigation.navigate('HealthUsage')} />
      {isSupervisor ? (
        <ListRow tone="green" icon="settings" title="Setup"
          subtitle="Program settings, channels, import past meals"
          onPress={() => navigation.navigate('SetupHub')} />
      ) : null}
    </Screen>
  );
}


/** Setup: everything that is not day-to-day, one level down. */
export function SetupHubScreen() {
  const navigation = useNav();
  return (
    <Screen>
      <ScreenHeader eyebrow="Organizer" title="Setup"
        subtitle="Program settings, channels and imports. Volunteer cleanup lives as filters on Volunteers." />
      <ListRow icon="settings" title="Program settings"
        subtitle="Organizer access, blocked numbers, signup link, branding"
        onPress={() => navigation.navigate('ProgramSettings')} />
      <ListRow icon="logo-whatsapp"
        title="WhatsApp / Facebook / Instagram"
        subtitle="Channel connections and message settings"
        onPress={() => navigation.navigate('ChannelSettings')} />
      <ListRow icon="cloud-upload" title="Import past meals"
        subtitle="Signups served before this app"
        onPress={() => navigation.navigate('HistoryImport')} />
      {IS_SIMULATION_ENV ? (
        <ListRow icon="flask" title="WhatsApp preview links"
          subtitle="Preview only — see replies without sending"
          onPress={() => navigation.navigate('SimulationLinks')} />
      ) : null}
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
    if (form.is_active && !form.address.trim()) {
      setError('Please add the shelter address. Volunteers need it before they sign up.');
      return;
    }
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
        const added = addedFamiliesText(
          shelter as unknown as Record<string, unknown>);
        const coords = missingCoordinatesText(shelter);
        setNotice([`${form.name.trim()} saved.`, added, coords]
          .filter(Boolean).join(' '));
      } else {
        const shelter = await api.createShelter({
          ...body, program_slug: currentProgram?.slug,
        });
        setSavedShelter(shelter);
        const added = addedFamiliesText(
          shelter as unknown as Record<string, unknown>);
        const coords = missingCoordinatesText(shelter);
        setNotice([
          `${shelter.name} added. Every current organizer can `
            + 'organize it.',
          added, coords,
        ].filter(Boolean).join(' '));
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
      <TextField required label="Shelter name" value={form.name}
        onChangeText={(v) => set({ name: v })} />
      <TextField label="City (optional)" value={form.city} onChangeText={(v) => set({ city: v })} />
      <TextField label="Area (optional)" value={form.area} onChangeText={(v) => set({ area: v })} />
      <TextField required label="Address" value={form.address}
        hint="Shown to signed-in volunteers before they sign up."
        onChangeText={(v) => set({ address: v })} />
      <TextField required label="Meals needed each service" value={form.meals_needed}
        onChangeText={(v) => set({ meals_needed: v })} keyboardType="number-pad" />
      <TextField label="Latitude (approximate, for nearby mapping)"
        value={form.latitude} onChangeText={(v) => set({ latitude: v })}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. 47.5810" />
      <TextField label="Longitude (approximate, for nearby mapping)"
        value={form.longitude} onChangeText={(v) => set({ longitude: v })}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. -122.1582" />
      {!form.latitude.trim() || !form.longitude.trim() ? (
        <Notice message="Add coordinates to auto-map nearby families." />
      ) : null}
      <TextField label="Shelter contact name (optional)" value={form.contact_name}
        onChangeText={(v) => set({ contact_name: v })} />
      <TextField label="Shelter contact phone (optional)" value={form.contact_phone}
        onChangeText={(v) => set({ contact_phone: v })} keyboardType="phone-pad" />
      <TextField label="Notes for volunteers (optional)" value={form.notes}
        hint="Entry, delivery window, packaging, parking, anything relevant. Leave empty if none."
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
          <GenerateSignupsButton shelterId={savedShelter.id}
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

/** Organizer: volunteer list. Cleanup queues are Show filters on
 * this one list (Kamal, Dec 28 2026), like Signup alerts land on
 * Signups filtered: same-phone and matched-record decision cards
 * inject above the rows, welcome batch control banners the
 * welcome-waiting filter, merge/orphan/welcome bulk actions run
 * in place. Supervisor-only filters stay hidden from coordinators
 * (phones/decisions are setup access). Setup keeps only program
 * settings, channels and Import past meals. */
const SUPERVISOR_FILTERS: VolunteerFilter[] = [
  'same_phone', 'matched_check', 'possible_duplicates', 'no_phone',
  'welcome_waiting', 'welcome_stop', 'marked_cleanup',
];
export function VolunteersScreen({ route }: {
  route?: { params?: { filter?: VolunteerFilter } };
} = {}) {
  const navigation = useNav();
  const { currentProgram, isSupervisor } = useAuth();
  const slug = currentProgram?.slug;
  const members = useAsync(
    () => (slug ? api.programMembers(slug) : Promise.resolve([])), [slug],
    { pollMs: LIST_POLL_MS });
  const membersLoaded = useRef(false);
  useEffect(() => {
    if (members.data) membersLoaded.current = true;
  }, [members.data]);
  useFocusEffect(useCallback(() => {
    if (membersLoaded.current) void members.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]));
  // Cleanup queues (supervisor only; endpoints enforce it too).
  const dupAsync = useAsync(
    () => (slug && isSupervisor
      ? api.duplicateReviews(slug, 'open') : Promise.resolve([])),
    [slug, isSupervisor]);
  const claimAsync = useAsync(
    () => (slug && isSupervisor
      ? api.claimEvents(slug) : Promise.resolve([])),
    [slug, isSupervisor]);
  const batchAsync = useAsync(
    () => (slug && isSupervisor
      ? api.whatsappSendBatches(slug) : Promise.resolve([])),
    [slug, isSupervisor]);
  const [dupReviews, setDupReviews] =
    useState<DuplicatePhoneReview[]>([]);
  const [claimEvents, setClaimEvents] = useState<ClaimEvent[]>([]);
  const [batches, setBatches] = useState<WhatsAppSendBatch[]>([]);
  useEffect(() => {
    if (dupAsync.data) setDupReviews(dupAsync.data);
  }, [dupAsync.data]);
  useEffect(() => {
    if (claimAsync.data) setClaimEvents(claimAsync.data);
  }, [claimAsync.data]);
  useEffect(() => {
    if (batchAsync.data) setBatches(batchAsync.data);
  }, [batchAsync.data]);
  const reloadQueues = () => {
    void dupAsync.reload(); void claimAsync.reload();
    void batchAsync.reload(); void members.reload();
  };

  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  type ShowFilter = VolunteerFilter;
  const allowed = (f?: VolunteerFilter) => Boolean(f)
    && (isSupervisor || !SUPERVISOR_FILTERS.includes(f!));
  const [showFilters, setShowFilters] = useState<ShowFilter[]>(
    allowed(route?.params?.filter) ? [route!.params!.filter!] : []);
  const [sortBy, setSortBy] = useState<'longest' | 'name' | 'most'>(
    'longest');
  const [shelterFilters, setShelterFilters] =
    useState<string[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [plusOpen, setPlusOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  useEffect(() => {
    const f = route?.params?.filter;
    if (allowed(f)) {
      setShowFilters((cur) => cur.includes(f!) ? cur : [...cur, f!]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route?.params?.filter, isSupervisor]);
  const toggleShow = (f: ShowFilter) => {
    setShowFilters((cur) => cur.includes(f)
      ? cur.filter((x) => x !== f) : [...cur, f]);
    setShowAll(false);
  };
  const toggleShelter = (shelterName: string) => {
    setShelterFilters((cur) => cur.includes(shelterName)
      ? cur.filter((x) => x !== shelterName) : [...cur, shelterName]);
    setShowAll(false);
  };

  const allMembers = members.data ?? [];
  type Member = (typeof allMembers)[number];
  const memberName = (m: Member) => m.family_name ?? m.family?.name;
  const familyIdOf = (m: Member) =>
    String(m.family_id ?? m.family?.id ?? '');
  const needsNameCount = allMembers.filter(
    (m) => isUnnamed(memberName(m))).length;
  const isInactive = (m: Member) => {
    const scheduled = m.fairness?.has_upcoming_accepted_shift
      || m.offered_sunday || m.auto_scheduling?.offered_sunday;
    const days = m.fairness?.days_since_last_served;
    return !scheduled && (days === null || days === undefined
      || days > 90);
  };
  const inactiveCount = allMembers.filter(isInactive).length;
  const shelterNamesOf = (m: Member) => mappedShelterNamesOf(
    m, m.auto_scheduling, m.whatsapp_opt_in);

  // Cleanup predicates.
  const openDup = dupReviews.filter((r) => r.status === 'open');
  const dupFamilyIds = new Set(openDup.map(
    (r) => String(r.existing_family ?? '')).filter(Boolean));
  const matchedEvents = claimEvents.filter((e) => e.needs_review);
  const matchedFamilyIds = new Set(matchedEvents.map(
    (e) => String(e.family_id ?? '')).filter(Boolean));
  const welcomeByFamily = new Map<string, {
    batchId: string; status: string; outcome?: string;
    cleanup_marked?: boolean;
  }[]>();
  for (const batch of batches) {
    for (const item of batch.items ?? []) {
      const list = welcomeByFamily.get(item.family_id) ?? [];
      list.push({ batchId: batch.id, status: item.status,
        outcome: item.outcome, cleanup_marked: item.cleanup_marked });
      welcomeByFamily.set(item.family_id, list);
    }
  }
  const welcomeHas = (m: Member,
    pred: (i: { status: string; outcome?: string;
      cleanup_marked?: boolean }) => boolean) =>
    (welcomeByFamily.get(familyIdOf(m)) ?? []).some(pred);
  const nameKey = (m: Member) => (memberName(m) ?? '')
    .toLowerCase().replace(/\bfamily\b/g, '').replace(/[^a-z]/g, '');
  const nameCounts = new Map<string, number>();
  for (const m of allMembers) {
    const key = nameKey(m);
    if (key && !isUnnamed(memberName(m))) {
      nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1);
    }
  }
  const isPossibleDuplicate = (m: Member) =>
    (nameCounts.get(nameKey(m)) ?? 0) > 1;
  const hasNoPhone = (m: Member) =>
    !(m.member_phones ?? []).length;
  const hasNoSignupOrInvite = (m: Member) =>
    !m.fairness?.has_upcoming_accepted_shift
    && !(m.pending_invite_count ?? 0)
    && !m.offered_sunday && !m.auto_scheduling?.offered_sunday;
  const invitationsOffReason = (m: Member) => (
    m.auto_scheduling_on ? null
      : m.is_blocked ? 'Blocked'
        : m.whatsapp_opt_in_status === 'opted_out' ? 'STOP / left'
          : m.auto_scheduling_requested ? 'Invitations requested'
            : shelterNamesOf(m).length === 0 ? 'No shelter'
              : 'Invitations off');
  const matchesShow = (m: Member, f: ShowFilter) => (
    f === 'needs_name' ? isUnnamed(memberName(m))
      : f === 'inactive' ? isInactive(m)
      : f === 'no_signup_or_invite' ? hasNoSignupOrInvite(m)
      : f === 'auto_off' ? !m.auto_scheduling_on
      : f === 'auto_requested' ? Boolean(m.auto_scheduling_requested)
      : f === 'auto_on' ? Boolean(m.auto_scheduling_on)
      : f === 'organizers' ? Boolean(m.is_organizer)
      : f === 'same_phone' ? dupFamilyIds.has(familyIdOf(m))
      : f === 'matched_check' ? matchedFamilyIds.has(familyIdOf(m))
      : f === 'possible_duplicates' ? isPossibleDuplicate(m)
      : f === 'no_phone' ? hasNoPhone(m)
      : f === 'welcome_waiting'
        ? welcomeHas(m, (i) => i.status === 'queued')
      : f === 'welcome_stop'
        ? welcomeHas(m, (i) => i.outcome === 'stop'
          || i.outcome === 'program_opt_out'
          || i.outcome === 'block_report')
      : welcomeHas(m, (i) => Boolean(i.cleanup_marked)));
  const countFor = (f: ShowFilter) => (
    f === 'same_phone' ? openDup.length
      : f === 'matched_check' ? matchedEvents.length
      : allMembers.filter((m) => matchesShow(m, f)).length);

  const matchesQuery = (m: Member) => {
    const tokens = query.trim().toLowerCase().split(/\s+/)
      .filter(Boolean);
    if (!tokens.length) return true;
    const fields = [memberName(m),
      ...(m.member_names ?? []), ...shelterNamesOf(m)]
      .map((value) => (value ?? '').toLowerCase());
    const phones = (m.member_phones ?? [])
      .map((p) => p.replace(/\D/g, ''));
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
  const filterShelters = [...new Set(allMembers
    .flatMap(shelterNamesOf))].sort();
  const visibleMembers = [...allMembers]
    .filter((m) => showFilters.every((f) => matchesShow(m, f)))
    .filter((m) => shelterFilters.length === 0
      || shelterNamesOf(m).some(
        (name) => shelterFilters.includes(name)))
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

  const showLabels: Record<ShowFilter, string> = {
    needs_name: `Needs name (${needsNameCount})`,
    inactive: `No Signup in 3 months (${inactiveCount})`,
    no_signup_or_invite:
      `No Signup or invite yet (${countFor('no_signup_or_invite')})`,
    auto_off:
      `Volunteer invitations off (${countFor('auto_off')})`,
    auto_on: 'Volunteer invitations on',
    auto_requested: `Requested invitations (${countFor('auto_requested')})`,
    organizers: 'Organizers',
    same_phone: `Same phone twice (${openDup.length})`,
    matched_check: `Matched record check (${matchedEvents.length})`,
    possible_duplicates:
      `Possible duplicates (${countFor('possible_duplicates')})`,
    no_phone: `No phone / name-only (${countFor('no_phone')})`,
    welcome_waiting: `Welcome waiting (${countFor('welcome_waiting')})`,
    welcome_stop: `Welcome STOP / left (${countFor('welcome_stop')})`,
    marked_cleanup: `Marked cleanup (${countFor('marked_cleanup')})`,
  };
  const visibleFilterKeys = (Object.keys(showLabels) as ShowFilter[])
    .filter((f) => isSupervisor
      || !SUPERVISOR_FILTERS.includes(f));
  const sortLabels = { longest: 'Longest since serving',
    name: 'Name', most: 'Most in 12 months' } as const;
  const activeCount = showFilters.length + shelterFilters.length
    + (query.trim() ? 1 : 0) + (sortBy !== 'longest' ? 1 : 0);
  const clearAllFilters = () => {
    setShowFilters([]); setShelterFilters([]);
    setQuery(''); setSortBy('longest'); setShowAll(false);
  };
  const add = async () => {
    if (!slug) return;
    if (!looksLikePhone(phone)) { setError('Enter a valid mobile number with country code.'); return; }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.addProgramMember(slug, {
        phone: phone.trim(),
        ...(name.trim() ? { name: name.trim() } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
      });
      setNotice(name.trim()
        ? `${name.trim()} added. They get a WhatsApp welcome; if they have no account, Signup links reach them on WhatsApp, no app needed.`
        : 'Family added.');
      setName(''); setPhone(''); setEmail('');
      await members.reload();
    } catch (e) { setError(errText(e, 'Could not add that volunteer.')); }
    finally { setBusy(false); }
  };

  // Welcome bulk mark/remove across batches (preview = selection
  // names in the confirm; nothing auto-selects on filter landing).
  const welcomeFilterOn = showFilters.some((f) => f === 'welcome_waiting'
    || f === 'welcome_stop' || f === 'marked_cleanup');
  const [welcomeSelected, setWelcomeSelected] = useState<string[]>([]);
  const runWelcomeBulk = async (action: 'mark' | 'remove') => {
    if (!slug || !welcomeSelected.length) return;
    const names = allMembers
      .filter((m) => welcomeSelected.includes(familyIdOf(m)))
      .map((m) => displayName(memberName(m)));
    const ok = await confirmAction(
      action === 'remove'
        ? `Remove ${welcomeSelected.length} from the program?`
        : `Mark ${welcomeSelected.length} for cleanup review?`,
      `${names.join(', ')} will be `
      + (action === 'remove'
        ? 'removed from this program and any queued welcome cancelled.'
        : 'marked for cleanup review. Nobody is removed.'),
      action === 'remove' ? 'Remove' : 'Mark');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const byBatch = new Map<string, string[]>();
      for (const fid of welcomeSelected) {
        for (const item of welcomeByFamily.get(fid) ?? []) {
          const list = byBatch.get(item.batchId) ?? [];
          if (!list.includes(fid)) list.push(fid);
          byBatch.set(item.batchId, list);
        }
      }
      let affected = 0;
      for (const [batchId, fids] of byBatch) {
        const updated = await api.cleanupWhatsAppBatch(
          slug, batchId, fids, action);
        affected += updated.cleanup_affected_family_ids?.length ?? 0;
        setBatches((all) => all.map(
          (b) => (b.id === updated.id ? updated : b)));
      }
      setNotice(`${affected} ${affected === 1 ? 'volunteer' : 'volunteers'} `
        + (action === 'remove'
          ? 'removed from the program; queued welcomes cancelled.'
          : 'marked for cleanup review.'));
      setWelcomeSelected([]);
      reloadQueues();
    } catch (e) {
      setError(errText(e, 'Cleanup did not go through. Nothing was changed.'));
    } finally { setBusy(false); }
  };

  // Merge in place: row Merge… keeps that family, pick duplicate.
  const [mergeKeepId, setMergeKeepId] = useState<string | undefined>();
  const [mergePickId, setMergePickId] = useState<string | undefined>();
  const [mergeQuery, setMergeQuery] = useState('');
  const [mergePreview, setMergePreview] =
    useState<FamilyMergeResult | undefined>();
  const mergeKeep = allMembers.find(
    (m) => familyIdOf(m) === mergeKeepId);
  const mergeChoices = allMembers.filter((m) => {
    const fid = familyIdOf(m);
    if (!fid || fid === mergeKeepId) return false;
    const q = mergeQuery.trim().toLowerCase();
    return !q || (memberName(m) ?? '').toLowerCase().includes(q)
      || (m.member_names ?? []).join(' ').toLowerCase().includes(q);
  }).sort((a, b) => Number(
    nameKey(b) === nameKey(mergeKeep ?? b))
    - Number(nameKey(a) === nameKey(mergeKeep ?? a)));
  const runMerge = async (confirm: boolean) => {
    if (!slug || !mergeKeepId || !mergePickId) return;
    if (confirm) {
      const gone = allMembers.find(
        (m) => familyIdOf(m) === mergePickId);
      const ok = await confirmAction(
        `Merge ${displayName(memberName(gone ?? mergeKeep!))} into ${displayName(memberName(mergeKeep!))}?`,
        'Hours, Signups, members, history and memberships '
        + 'combine into the kept family. The duplicate record '
        + 'is deleted. This cannot be undone.',
        'Merge families');
      if (!ok) return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.familyMerge(
        slug, mergeKeepId, mergePickId, confirm);
      setMergePreview(result);
      if (confirm) {
        setNotice(`Merged. ${result.surviving.family_name} now has `
          + `${result.surviving_after?.members ?? '?'} member(s) and `
          + `${result.surviving_after?.service_records ?? '?'} `
          + 'service record(s).');
        setMergeKeepId(undefined); setMergePickId(undefined);
        setMergePreview(undefined);
        reloadQueues();
      }
    } catch (e) {
      setError(errText(e, 'Merge did not go through. Nothing changed.'));
    } finally { setBusy(false); }
  };

  // Name-only orphan cleanup under the no-phone filter.
  const [orphan, setOrphan] =
    useState<OrphanCleanupResult | undefined>();
  const runOrphan = async (mode: 'dry-run' | 'run') => {
    if (!slug) return;
    if (mode === 'run') {
      const ok = await confirmAction(
        'Remove name-only families?',
        'Families with no phone number and no login in this program '
        + 'will be deleted, including any service records counted in '
        + 'the preview. Families used by another program are kept.',
        'Remove them');
      if (!ok) return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.orphanCleanup(slug, mode);
      setOrphan(result);
      if (mode === 'run') {
        setNotice(`Removed ${result.counts.families_removed} `
          + 'name-only family record(s).');
        reloadQueues();
      }
    } catch (e) {
      setError(errText(e, 'Cleanup did not go through. Nothing changed.'));
    } finally { setBusy(false); }
  };

  // Select mode + bulk turn-on / remove (supervisor only).
  // Nothing is ever auto-selected; turn-on needs attestation.
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [bulkConfirm, setBulkConfirm] =
    useState<'on' | 'remove' | null>(null);
  const [attested, setAttested] = useState(false);
  const shownMembers = visibleMembers.slice(
    0, showAll ? undefined : 50);
  const selectedMembers = allMembers.filter(
    (m) => selected.includes(familyIdOf(m)));
  const upcomingSelected = selectedMembers.filter(
    (m) => m.fairness?.has_upcoming_accepted_shift).length;
  const exitSelect = () => {
    setSelectMode(false); setSelected([]);
    setBulkConfirm(null); setAttested(false);
  };
  const runBulk = async () => {
    if (!slug || !selected.length || !bulkConfirm) return;
    if (bulkConfirm === 'on' && !attested) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      if (bulkConfirm === 'on') {
        const r = await api.bulkTurnOnInvitations(slug, selected);
        setNotice(`${r.turned_on_count} turned on`
          + (r.skipped_count
            ? `, ${r.skipped_count} skipped: `
              + r.skipped.map((x) => `${displayName(x.family_name)} `
                + `(${x.reason_label})`).join(', ')
            : '') + '.');
      } else {
        const r = await api.bulkRemoveMembers(slug, selected);
        setNotice(`${r.removed_count} removed from the program`
          + (r.invites_cancelled
            ? `, ${r.invites_cancelled} pending `
              + `${r.invites_cancelled === 1 ? 'invite' : 'invites'} `
              + 'cancelled' : '')
          + (r.skipped_count
            ? `, ${r.skipped_count} skipped: `
              + r.skipped.map((x) => `${displayName(x.family_name)} `
                + `(${x.reason_label})`).join(', ')
            : '') + '.');
      }
      exitSelect();
      reloadQueues();
    } catch (e) {
      setError(errText(e, 'That did not go through. Nothing changed.'));
    } finally { setBusy(false); }
  };

  const queueCards = (
    (showFilters.includes('same_phone') && openDup.length > 0)
    || (showFilters.includes('matched_check')
      && matchedEvents.length > 0));

  return (
    <Screen onRefresh={reloadQueues}
      refreshing={members.refreshing}>
      <View style={{ flexDirection: 'row', alignItems: 'center',
        justifyContent: 'space-between' }}>
        <Text style={typography.title}>Volunteers</Text>
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <Chip label={activeCount
              ? `Filter (${activeCount})` : 'Filter'}
            selected={filterOpen || activeCount > 0}
            onPress={() => setFilterOpen(!filterOpen)} />
          <Pressable accessibilityRole="button"
            accessibilityLabel="Add, upload or invite volunteers"
            accessibilityState={{ expanded: plusOpen }}
            onPress={() => setPlusOpen(!plusOpen)}
            style={({ pressed }) => [{
              width: 44, height: 44, borderRadius: 22,
              alignItems: 'center', justifyContent: 'center',
              backgroundColor: plusOpen ? colors.purple
                : colors.purpleTint,
            }, pressed && { opacity: 0.8 }]}>
            <AppIcon name="add" size={26}
              color={plusOpen ? '#fff' : colors.purple} />
          </Pressable>
        </View>
      </View>
      {plusOpen ? (
        <Card>
          <ListRow icon="person-add" title="Add volunteer"
            subtitle="Add one family by phone number"
            onPress={() => { setPlusOpen(false); setAddOpen(true); }} />
          <ListRow icon="cloud-upload" title="Upload volunteers"
            subtitle="Import a list of families"
            onPress={() => {
              setPlusOpen(false);
              navigation.navigate('VolunteerImport');
            }} />
          <ListRow icon="share-social" title="Invite volunteers"
            subtitle="Share the signup link so families join themselves"
            onPress={() => {
              setPlusOpen(false);
              const url = absoluteSignupUrl(
                currentProgram?.signup_url, slug);
              void shareOrCopy(
                `Join Annalakshmi and cook a meal for a local shelter: ${url}`)
                .then((r) => setNotice(r === 'copied'
                  ? 'Signup link copied. Paste it anywhere to share.'
                  : r === 'shared' ? 'Signup link shared.'
                    : `Copy this signup link: ${url}`));
            }} />
        </Card>
      ) : null}
      {!addOpen && notice ? <Notice message={notice} tone="success" /> : null}
      {!addOpen && error ? <Notice message={error} tone="error" /> : null}
      {isSupervisor && (dupAsync.error || claimAsync.error
        || batchAsync.error) ? (
        <Notice tone="error" message={
          'Cleanup queues could not load: '
          + (dupAsync.error ?? claimAsync.error ?? batchAsync.error)} />
      ) : null}
      {addOpen ? (
        <Card>
          <Text style={typography.heading}>Add a volunteer by phone</Text>
          <Text style={typography.small}>
            With a name, a new phone-only volunteer is created (no
            login account). Without a name, an existing family with
            that phone is added.
          </Text>
          <TextField label="Name (optional, for a new phone-only volunteer)"
            value={name} onChangeText={setName}
            placeholder="e.g. Priya Sharma" />
          <TextField required label="Mobile / WhatsApp number" value={phone}
            onChangeText={setPhone} keyboardType="phone-pad"
            placeholder="Mobile number" />
          <TextField label="Email (optional)" value={email}
            onChangeText={setEmail} keyboardType="email-address"
            autoCapitalize="none" />
          {notice ? <Notice message={notice} tone="success" /> : null}
          {error ? <Notice message={error} tone="error" /> : null}
          <Button title="Add volunteer" onPress={add} loading={busy} />
        </Card>
      ) : null}
      {filterOpen ? (
        <Card>
          <Text style={typography.heading}>Sort</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {([['longest', 'Longest since serving'], ['name', 'Name'],
              ['most', 'Most in 12 months']] as const).map(([v, label]) => (
              <Chip key={v} label={label} selected={sortBy === v}
                onPress={() => setSortBy(v)} />
            ))}
          </View>
          <Text style={typography.heading}>Show</Text>
          <Text style={typography.small}>
            Pick as many as you like. A family must match all of them.
            Cleanup queues are filters here, with their actions in
            place.
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {visibleFilterKeys.map((f) => (
              <Chip key={f} label={showLabels[f]}
                selected={showFilters.includes(f)}
                onPress={() => toggleShow(f)} />
            ))}
          </View>
          {filterShelters.length ? (<>
            <Text style={typography.heading}>Shelter</Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
              {filterShelters.map((shelterName) => (
                <Chip key={shelterName} label={shelterName}
                  selected={shelterFilters.includes(shelterName)}
                  onPress={() => toggleShelter(shelterName)} />
              ))}
            </View>
          </>) : null}
          <Button title="Done" variant="secondary"
            onPress={() => setFilterOpen(false)} />
        </Card>
      ) : null}
      {needsNameCount ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Show ${needsNameCount} volunteers who need a name`}
          onPress={() => { if (!showFilters.includes('needs_name')) toggleShow('needs_name'); }}>
          <Notice tone="error"
            message={`⚠ ${needsNameCount} volunteer${needsNameCount === 1 ? ' needs' : 's need'} a name — tap to show`} />
        </Pressable>
      ) : null}
      {inactiveCount ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`Show ${inactiveCount} families with no scheduled Signup and none in the last 3 months`}
          onPress={() => { if (!showFilters.includes('inactive')) toggleShow('inactive'); }}>
          <Notice
            message={`⚠ ${inactiveCount} famil${inactiveCount === 1 ? 'y' : 'ies'}: no Signup scheduled, none in 3 months — tap to show`} />
        </Pressable>
      ) : null}
      <TextField label="Search volunteers" value={query}
        onChangeText={(value) => { setQuery(value); setShowAll(false); }}
        placeholder="Name, member, phone, shelter"
        autoCapitalize="none" />
      {activeCount ? (
        <View style={{ gap: 6 }}>
          <Text style={typography.small}>Active filters</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {showFilters.map((f) => (
              <Chip key={f} label={`${showLabels[f]} ✕`} selected
                onPress={() => toggleShow(f)} />
            ))}
            {shelterFilters.map((shelterName) => (
              <Chip key={shelterName} label={`${shelterName} ✕`} selected
                onPress={() => toggleShelter(shelterName)} />
            ))}
            {query.trim() ? (
              <Chip label={`Search: ${query.trim()} ✕`} selected
                onPress={() => { setQuery(''); setShowAll(false); }} />
            ) : null}
            {sortBy !== 'longest' ? (
              <Chip label={`Sort: ${sortLabels[sortBy]} ✕`} selected
                onPress={() => setSortBy('longest')} />
            ) : null}
            <Chip label="Clear all" onPress={clearAllFilters} />
          </View>
        </View>
      ) : null}

      {/* Decision cards for the queue filters. */}
      {showFilters.includes('same_phone') && slug ? (<>
        <Text style={typography.heading}>
          Same phone number twice — your decision
        </Text>
        <Text style={typography.small}>
          Uploaded rows whose phone already belongs to a volunteer.
          They are never skipped, merged, or duplicated on their own.
        </Text>
        {openDup.length === 0 ? (
          <Text style={typography.body}>
            Nothing waiting here.
          </Text>) : openDup.map((review) => (
          <DuplicateReviewCard key={review.id} slug={slug}
            review={review}
            onResolved={(updated, message) => {
              setNotice(message);
              setDupReviews((all) => all.filter(
                (r) => r.id !== updated.id));
              void members.reload();
            }} />
        ))}
      </>) : null}
      {showFilters.includes('matched_check') && slug ? (<>
        <Text style={typography.heading}>
          Matched records — check these
        </Text>
        <Text style={typography.small}>
          Signed in with their phone and matched an old record. The
          WhatsApp code proves they hold the phone; only check a
          name that does not match or past service to look at.
        </Text>
        {matchedEvents.length === 0 ? (
          <Text style={typography.body}>
            Nothing needs a check.
          </Text>) : matchedEvents.map((event) => (
          <ClaimEventCard key={event.id} slug={slug} event={event}
            onUpdated={(updated, message) => {
              setNotice(message);
              setClaimEvents((all) => all.map(
                (e) => (e.id === updated.id ? updated : e)));
            }} />
        ))}
      </>) : null}
      {showFilters.includes('welcome_waiting') && slug ? (<>
        <Text style={typography.heading}>Welcome message groups</Text>
        <Text style={typography.small}>
          Welcomes send in small groups: the first group sends, then
          sending pauses while you check replies. The next group
          never sends on its own.
        </Text>
        {batches.filter((b) => b.status !== 'completed').length === 0
          ? <Text style={typography.body}>
              No welcome group is waiting on you.
            </Text>
          : batches.filter((b) => b.status !== 'completed')
            .map((batch) => (
              <WelcomeBatchCard key={batch.id} slug={slug}
                batch={batch} members={allMembers}
                onBatch={(updated) => setBatches((all) => all.map(
                  (b) => (b.id === updated.id ? updated : b)))}
                onRefresh={() => void batchAsync.reload()} />
            ))}
      </>) : null}
      {showFilters.includes('no_phone') && isSupervisor ? (
        <Card>
          <Text style={typography.heading}>Name-only families</Text>
          <Text style={typography.body}>
            Every family needs at least one phone number. Preview
            counts records here with no phone and no login; families
            another group still uses are never removed here.
          </Text>
          <Button title="Preview (deletes nothing)" variant="secondary"
            loading={busy} onPress={() => void runOrphan('dry-run')} />
          {orphan ? (<>
            <Text style={typography.body}>
              {orphan.counts.orphan_families} name-only family{' '}
              {orphan.counts.orphan_families === 1 ? 'record' : 'records'},{' '}
              {orphan.counts.members_removed}{' '}
              {orphan.counts.members_removed === 1 ? 'member' : 'members'},{' '}
              {orphan.counts.service_records_removed} service{' '}
              {orphan.counts.service_records_removed === 1
                ? 'record' : 'records'} would be removed
              {orphan.mode === 'run'
                ? ` · ${orphan.counts.families_removed} removed` : ''}.
            </Text>
            {orphan.family_names.length ? (
              <Text style={typography.small}>
                {orphan.family_names.join(', ')}
              </Text>) : null}
            {orphan.mode === 'dry-run'
              && orphan.counts.orphan_families > 0 ? (
                <Button title="Remove name-only families"
                  variant="danger" loading={busy}
                  onPress={() => void runOrphan('run')} />
              ) : null}
          </>) : null}
        </Card>
      ) : null}
      {mergeKeep && isSupervisor ? (
        <Card>
          <Text style={typography.heading}>
            Merge a duplicate into{' '}
            {displayName(memberName(mergeKeep))}
          </Text>
          <Text style={typography.small}>
            Pick the duplicate record. Preview first; nothing changes
            until you confirm.
          </Text>
          <TextField label="Search families" value={mergeQuery}
            onChangeText={setMergeQuery} placeholder="Type a name"
            autoCapitalize="none" />
          {mergeChoices.slice(0, 15).map((m) => (
            <CheckboxRow key={familyIdOf(m)}
              label={displayName(memberName(m))}
              description={(m.member_names ?? []).join(', ')
                || undefined}
              value={mergePickId === familyIdOf(m)}
              onChange={() => {
                setMergePickId(familyIdOf(m));
                setMergePreview(undefined);
              }} />
          ))}
          <Button title={mergePickId
              ? 'Preview merge' : 'Pick the duplicate above'}
            variant="secondary" loading={busy}
            disabled={!mergePickId}
            onPress={() => void runMerge(false)} />
          {mergePreview ? (<>
            <Text style={typography.body}>
              Keep {mergePreview.surviving.family_name}:{' '}
              {mergePreview.surviving.members} members,{' '}
              {mergePreview.surviving.service_records} services.
              Merge in {mergePreview.absorbed.family_name}:{' '}
              {mergePreview.absorbed.members} members,{' '}
              {mergePreview.absorbed.service_records} services.
            </Text>
            {mergePreview.mode === 'preview' ? (
              <Button title="Confirm merge" loading={busy}
                onPress={() => void runMerge(true)} />
            ) : null}
          </>) : null}
          <Button title="Cancel merge" variant="ghost"
            onPress={() => {
              setMergeKeepId(undefined); setMergePickId(undefined);
              setMergePreview(undefined);
            }} />
        </Card>
      ) : null}
      {welcomeFilterOn && isSupervisor ? (
        <Card>
          <Text style={typography.heading}>Welcome cleanup</Text>
          <Text style={typography.small}>
            Tick families below, then mark for cleanup review or
            remove them. Nothing is selected for you.
            {welcomeSelected.length
              ? ` ${welcomeSelected.length} selected.` : ''}
          </Text>
          <Button title={`Mark ${welcomeSelected.length} for cleanup review`}
            variant="secondary" loading={busy}
            disabled={!welcomeSelected.length}
            onPress={() => void runWelcomeBulk('mark')} />
          <Button title={`Remove ${welcomeSelected.length} from program`}
            variant="danger" loading={busy}
            disabled={!welcomeSelected.length}
            onPress={() => void runWelcomeBulk('remove')} />
        </Card>
      ) : null}

      {members.data ? <Text style={typography.small}>
        {visibleMembers.length} of {allMembers.length} families
      </Text> : null}
      {isSupervisor && visibleMembers.length ? (
        selectMode ? (
          <Card>
            <Text style={typography.heading}>
              {selected.length} selected
            </Text>
            <Text style={typography.small}>
              Tick families below. Nothing is selected for you.
            </Text>
            <Button title={`Select all ${shownMembers.length} shown`}
              variant="secondary" disabled={busy}
              onPress={() => setSelected((cur) => [...new Set([
                ...cur,
                ...shownMembers.map(familyIdOf).filter(Boolean)])])} />
            {bulkConfirm === 'on' ? (<>
              <Text style={typography.body}>
                Turn on volunteer invitations for{' '}
                {selectedMembers.map(
                  (m) => displayName(memberName(m))).join(', ')}?
              </Text>
              <Text style={typography.small}>
                Invitation only. Nothing is assigned until they
                accept. Only a few families are invited at a time
                to avoid spam, and each family is reminded before
                the next family is invited. They can decline or
                ask for another date. Families who cannot be
                turned on are skipped with a reason.
              </Text>
              <CheckboxRow
                label="These families agreed to volunteer invitations"
                value={attested} onChange={setAttested} />
              <Button title={`Turn on invitations (${selected.length})`}
                loading={busy} disabled={!selected.length || !attested}
                onPress={() => void runBulk()} />
            </>) : bulkConfirm === 'remove' ? (<>
              <Text style={typography.body}>
                Remove {selectedMembers.map(
                  (m) => displayName(memberName(m))).join(', ')}{' '}
                from the program?
              </Text>
              <Text style={typography.small}>
                History is kept and they can be added back.
                Pending invites are cancelled.
                {upcomingSelected
                  ? ` ${upcomingSelected} ha${upcomingSelected === 1
                    ? 's' : 've'} an upcoming Signup and will be `
                    + 'skipped; remove those one by one after '
                    + 'unassigning.'
                  : ''}
              </Text>
              <Button title={`Remove from program (${selected.length})`}
                variant="danger" loading={busy}
                disabled={!selected.length}
                onPress={() => void runBulk()} />
            </>) : (<>
              <Button title={`Turn on invitations (${selected.length})`}
                loading={busy} disabled={!selected.length}
                onPress={() => { setAttested(false);
                  setBulkConfirm('on'); }} />
              <Button title={`Remove from program (${selected.length})`}
                variant="danger" loading={busy}
                disabled={!selected.length}
                onPress={() => setBulkConfirm('remove')} />
            </>)}
            <Button title={bulkConfirm ? 'Back' : 'Cancel select'}
              variant="ghost" disabled={busy}
              onPress={() => (bulkConfirm
                ? setBulkConfirm(null) : exitSelect())} />
          </Card>
        ) : (
          <Button title="Select families" variant="secondary"
            onPress={() => setSelectMode(true)} />
        )
      ) : null}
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
          : visibleMembers.length === 0 && !queueCards
            ? <EmptyState
                title="No volunteers match"
                message="Clear a filter above, or clear all, to see everyone."
                actionTitle="Clear all filters"
                onAction={clearAllFilters} />
            : visibleMembers.slice(0, showAll ? undefined : 50).map((m) => {
              const fid = familyIdOf(m);
              return (
              <Card key={String(m.id)}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Open ${displayName(memberName(m))} family details`}
                  onPress={() => fid && navigation.navigate(
                    'FamilyDetail', { familyId: fid })}>
                  <View style={{ flexDirection: 'row',
                    alignItems: 'center', gap: 8 }}>
                    <FamilyAvatar
                      name={displayName(memberName(m))}
                      avatarUrl={m.family?.avatar_url} size={36} />
                    <Text style={typography.body}>
                      {displayName(memberName(m))} ›
                    </Text>
                  </View>
                  {(m.member_names ?? []).length ? (
                    <IconLabel icon="people"
                      label={(m.member_names ?? []).join(', ')} />
                  ) : null}
                  <View style={{ flexDirection: 'row',
                    flexWrap: 'wrap', gap: 14 }}>
                    <IconLabel icon="time-outline"
                      label={`${m.fairness?.days_since_last_served !== null
                        && m.fairness?.days_since_last_served !== undefined
                        ? `${m.fairness.days_since_last_served}d ago`
                        : 'never'}`} />
                    <IconLabel icon="restaurant-outline"
                      label={`${m.fairness?.services_last_12m
                        ?? m.fairness?.services_12m ?? 0} · 12 mo`} />
                    {shelterNamesOf(m).length ? (
                      <IconLabel icon="home-outline"
                        label={shelterNamesOf(m).join(', ')} />
                    ) : null}
                  </View>
                  <PastCookPhotos photos={m.past_cook_photos} />
                </Pressable>
                {invitationsOffReason(m) ? (
                  <View style={{ flexDirection: 'row',
                    flexWrap: 'wrap', gap: 8 }}>
                    <Chip label={invitationsOffReason(m)!} />
                    {hasNoSignupOrInvite(m) ? (
                      <Chip label="No Signup or invite yet" />
                    ) : null}
                  </View>
                ) : null}
                {selectMode && isSupervisor && fid ? (
                  <CheckboxRow
                    label={`Select ${displayName(memberName(m))}`}
                    value={selected.includes(fid)}
                    onChange={(v) => setSelected((cur) => (v
                      ? [...cur, fid]
                      : cur.filter((x) => x !== fid)))} />
                ) : null}
                {welcomeFilterOn && isSupervisor && fid ? (
                  <CheckboxRow
                    label={`Select ${displayName(memberName(m))} for welcome cleanup`}
                    value={welcomeSelected.includes(fid)}
                    onChange={(v) => setWelcomeSelected((cur) => (v
                      ? [...cur, fid]
                      : cur.filter((x) => x !== fid)))} />
                ) : null}
                {showFilters.includes('auto_requested')
                  && m.auto_scheduling_requested && fid ? (
                  <Button title="Review & turn on invitations"
                    variant="secondary"
                    onPress={() => navigation.navigate(
                      'FamilyDetail', { familyId: fid, section: 'auto' })} />
                ) : null}
                {isSupervisor && fid
                  && (showFilters.includes('possible_duplicates')
                    || isPossibleDuplicate(m)) ? (
                  <Button title="Merge a duplicate into this family…"
                    variant="secondary"
                    onPress={() => {
                      setMergeKeepId(fid);
                      setMergePickId(undefined);
                      setMergePreview(undefined);
                      setMergeQuery('');
                    }} />
                ) : null}
              </Card>);
            })}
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
    name: '',
    primary_name: '', primary_phone: '',
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [autoBusy, setAutoBusy] = useState(false);
  const [autoNotice, setAutoNotice] = useState<string | undefined>();
  const [autoError, setAutoError] = useState<string | undefined>();
  const [autoAttested, setAutoAttested] = useState(false);
  // Family members section: one member form at a time
  // ('new' = adding, otherwise the member id being edited).
  const [editingMember, setEditingMember] =
    useState<string | undefined>();
  const [memberForm, setMemberForm] = useState({
    name: '', phone: '', relationship: 'spouse',
    is_primary: false, is_minor: null as boolean | null,
  });
  const [memberBusy, setMemberBusy] = useState(false);
  const [memberNotice, setMemberNotice] =
    useState<string | undefined>();
  const [memberError, setMemberError] =
    useState<string | undefined>();
  // Auto-scheduling needs at least one mapped shelter: the
  // nearby-shelter picker below maps the picked shelter and its
  // direct 10-mile neighbors when turning on (or adding more).
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const [nearbyShelter, setNearbyShelter] =
    useState<Shelter | undefined>();

  useEffect(() => {
    const d = detail.data;
    if (d) {
      setForm({
        name: d.name ?? '',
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
        name: form.name.trim(),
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
        ? 'Hard delete removes the family record entirely. It is refused if they have service/Signup history or other program/role ties. The login user, if any, is kept.'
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
      is_primary: false, is_minor: null as boolean | null,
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
    if (memberForm.is_minor === null) {
      setMemberError('Choose Yes or No for Child under 18.');
      return;
    }
    if (memberForm.is_minor && memberForm.phone.trim()) {
      setMemberError('Children under 18 are kept private, so no '
        + 'phone number is stored for them. Clear the number '
        + 'or choose No for an adult.');
      return;
    }
    setMemberBusy(true);
    setMemberError(undefined); setMemberNotice(undefined);
    const lockedMember = editingMember !== 'new'
      ? (detail.data?.members ?? []).find(
        (m) => String(m.id) === editingMember && m.has_login)
      : undefined;
    const body = {
      name: memberForm.name.trim(),
      relationship: memberForm.relationship,
      // A login number is identity, not contact detail: always send
      // the stored number unchanged so other details can still save.
      phone: lockedMember?.phone ?? memberForm.phone.trim(),
      is_primary: memberForm.is_primary,
      is_minor_override: lockedMember
        ? lockedMember.is_minor_override ?? false : memberForm.is_minor,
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
      + 'The family\'s Signup history stays with the family.',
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
  /** Explicit organizer switch for auto-scheduling (off by
   * default). Turning on requires at least one mapped shelter:
   * select a nearby shelter here (its direct 10-mile neighbors
   * are mapped too) or use the shelters already mapped.
   * Turning off keeps manual picking. */
  const toggleAutoScheduling = async (turnOn: boolean) => {
    if (!slug) return;
    const familyName = detail.data?.name ?? 'this family';
    const mappedNames = mappedShelterNamesOf(
      detail.data, detail.data?.auto_scheduling,
      detail.data?.whatsapp_opt_in);
    const shelter = nearbyShelter;
    const wasOn = schedulingModeOf(
      detail.data?.whatsapp_opt_in) === 'auto';
    if (turnOn && !wasOn && !autoAttested) {
      setAutoError('Tick the attestation that this family agreed '
        + 'to volunteer invitations first.');
      return;
    }
    if (turnOn && !shelter && mappedNames.length === 0) {
      setAutoError('Select a nearby shelter first. This family '
        + 'will also be mapped to other nearby shelters within '
        + '10 miles, and Signups at those shelters are the ones '
        + 'offered automatically.');
      return;
    }
    const ok = await confirmAction(
      turnOn && wasOn ? 'Add these shelters?'
        : turnOn ? 'Turn on invitations?'
        : 'Turn off invitations?',
      turnOn
        ? `Family: ${familyName}\n`
          + (shelter
            ? `Nearby shelter: ${shelter.name}\n`
              + `${nearbyMappingNote(shelter, shelters.data ?? [],
                'This family')}\n\n`
            : `Shelters: ${mappedNames.join(', ')}\n\n`)
          + 'Signups at the shelters this family is mapped to '
          + 'may be offered automatically on WhatsApp, starting '
          + 'with the next open Signup. Nearby shelters that '
          + 'still need a family that Signup are grouped into '
          + 'the same Signup when they accept.\n'
          + 'Families who have not served in the longest time '
          + 'are invited first. Invites expire in 3 days.\n'
          + 'Nothing is booked without their reply. You can turn '
          + 'this off any time.'
        : `Family: ${familyName}\n`
          + `Shelters: ${mappedNames.length
            ? mappedNames.join(', ') : 'none selected yet'}\n\n`
          + 'No Signups will be offered automatically. They can '
          + 'still pick Signups themselves and will still get '
          + 'confirmations and reminders for Signups they chose. '
          + 'You can turn invitations back on any time.',
      turnOn && wasOn ? 'Add shelters'
        : turnOn ? 'Turn on' : 'Turn off');
    if (!ok) return;
    setAutoBusy(true); setAutoError(undefined); setAutoNotice(undefined);
    try {
      const result = await api.recordWhatsAppOptIn(
        slug, familyId, turnOn ? 'auto' : 'manual_only',
        turnOn
          ? 'Organizer attested this family agreed to volunteer '
            + 'invitations in the app'
            + (shelter ? ` (nearby shelter: ${shelter.name}).` : '.')
          : 'Organizer turned off volunteer invitations in the app.',
        turnOn ? shelter?.id : undefined);
      const offered = offeredSignupOf(
        result.auto_scheduling, result, result.whatsapp_opt_in);
      const reason = ({
        already_accepted: 'They already hold an upcoming Signup.',
        no_open_sunday: 'There is no open Signup at their '
          + 'shelters to offer yet.',
        no_open_sunday_on_or_after_eligibility_date:
          'No open Signup could be offered yet.',
        unknown: 'WhatsApp agreement is still unknown, so no '
          + 'Signup message can be sent yet.',
        opted_out: 'They have opted out of WhatsApp messages, so '
          + 'no Signup was offered.',
        membership_not_active: 'Their membership is not active, '
          + 'so no Signup was offered.',
        no_adult_contact: 'No adult contact number is on file, '
          + 'so no Signup was offered.',
        minor_no_adult_contact: 'No adult contact number is on '
          + 'file, so no Signup was offered.',
      } as Record<string, string>)[result.offer_reason ?? ''];
      const resultMapped = mappedNamesFromResponse(
        result as unknown as Record<string, unknown>);
      const computed = shelter
        ? [shelter.name, ...nearbyShelters(
          shelter, shelters.data ?? []).map((s) => s.name)]
        : [];
      const nowMapped = [...new Set([
        ...mappedNames,
        ...(resultMapped.length ? resultMapped : computed)])];
      setAutoNotice(turnOn
        ? (wasOn
          ? `Shelters added for ${familyName}. `
            + 'Volunteer invitations stay on. '
          : `Volunteer invitations are on for ${familyName}. `)
          + (nowMapped.length
            ? `Shelters: ${nowMapped.join(', ')}. ` : '')
          + (offered
            ? `Offered Signup: ${offeredSignupText(offered)}.`
            : `No Signup offered yet.${reason ? ` ${reason}` : ''}`)
        : `Volunteer invitations are off for ${familyName}. `
          + 'They can still pick Signups themselves.');
      await detail.reload();
    } catch (e) {
      setAutoError(errText(e,
        'Volunteer invitations were not changed. Nothing was changed.'));
    } finally { setAutoBusy(false); }
  };

  if (detail.loading) return <Screen><Loading /></Screen>;
  if (detail.error) {
    return <Screen><ErrorState message={detail.error} onRetry={detail.reload} /></Screen>;
  }
  const counts = history.data?.counts;
  const optIn = detail.data?.whatsapp_opt_in;
  const autoOn = schedulingModeOf(optIn) === 'auto';
  const mappedNames = mappedShelterNamesOf(
    detail.data, detail.data?.auto_scheduling, optIn);
  const autoOffered = offeredSignupOf(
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
  const editingMemberRecord = editingMember && editingMember !== 'new'
    ? (detail.data?.members ?? []).find(
      (m) => String(m.id) === editingMember)
    : undefined;
  const phoneLocked = Boolean(editingMemberRecord?.has_login);
  const editingFirstName = (editingMemberRecord?.name
    ?? memberForm.name).trim().split(/\s+/)[0] || 'them';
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
        <TextField required label="Family name" value={form.name}
          onChangeText={(v) => set({ name: v })} />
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
            <TextField required label="Name" value={memberForm.name}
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
            <MemberAgeQuestion disabled={phoneLocked}
              value={memberForm.is_minor}
              onChange={(v) => setMemberForm(
                (f) => ({ ...f, is_minor: v,
                  phone: v ? '' : f.phone,
                  is_primary: v ? false : f.is_primary }))} />
            {memberForm.is_minor ? (
              <Text style={typography.small}>
                No phone or login for this member.
              </Text>
            ) : null}
            {memberForm.is_minor === false && phoneLocked ? (
              <View style={{ gap: spacing.sm }}>
                <Text style={typography.bodyStrong}>
                  Mobile / WhatsApp number
                </Text>
                <View accessible
                  accessibilityLabel={
                    `Mobile / WhatsApp number, ${memberForm.phone}, locked`}
                  accessibilityHint="Signs in with this number. It cannot be changed here."
                  style={{
                    minHeight: 52, flexDirection: 'row',
                    alignItems: 'center', gap: spacing.sm,
                    paddingHorizontal: spacing.md,
                    paddingVertical: spacing.sm,
                    borderWidth: 1.5, borderColor: colors.muted,
                    borderRadius: radius.md,
                    backgroundColor: colors.purpleTint,
                  }}>
                  <Text style={[typography.body, {
                    flex: 1, color: colors.muted,
                  }]}>{memberForm.phone}</Text>
                  <AppIcon name="lock-closed" size={22}
                    color={colors.purple} />
                </View>
                <View style={{
                  gap: spacing.xs, padding: spacing.md,
                  borderRadius: radius.md,
                  backgroundColor: colors.purpleTint,
                }}>
                  <Text style={[typography.bodyStrong,
                    { color: colors.purple }]}>
                    Signs in with this number
                  </Text>
                  <Text style={typography.body}>
                    It cannot be changed here. Ask {editingFirstName} to
                    sign in with their current number, then use Profile
                    {' > '}Change phone number (WhatsApp verified).
                  </Text>
                </View>
              </View>
            ) : memberForm.is_minor === false ? (
              <>
                <TextField label="Mobile / WhatsApp number (optional)"
                  value={memberForm.phone}
                  onChangeText={(v) => setMemberForm(
                    (f) => ({ ...f, phone: v }))}
                  keyboardType="phone-pad"
                  placeholder="Mobile number" />
                {editingMemberRecord ? (
                  <View style={{
                    gap: spacing.xs, padding: spacing.md,
                    borderRadius: radius.md,
                    backgroundColor: colors.successTint,
                  }}>
                    <Text style={[typography.bodyStrong,
                      { color: colors.success }]}>
                      No login yet
                    </Text>
                    <Text style={typography.body}>
                      Correcting a wrong number is fine.{' '}
                      {editingFirstName} will sign in with the corrected
                      number and claim this family record.
                    </Text>
                  </View>
                ) : null}
              </>
            ) : null}
            {memberForm.is_minor === false ? (
            <CheckboxRow label="Primary contact"
              description="The main contact for this family. Making this member primary replaces the current primary contact."
              value={memberForm.is_primary}
              onChange={(v) => setMemberForm(
                (f) => ({ ...f, is_primary: v }))} />
            ) : null}
            <Button title={phoneLocked
              ? 'Save name / other details' : 'Save'}
              loading={memberBusy}
              onPress={() => void saveMember()} />
            {editingMemberRecord && !phoneLocked
              && memberForm.is_minor === false ? (
                <Text style={typography.small}>
                  A number that already has a login is still refused.
                  No silent merge.
                </Text>
              ) : null}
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
        <Text style={typography.heading}>Volunteer invitations</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8,
          alignItems: 'center' }}>
          <Chip label={autoOn ? 'On' : 'Off'} selected={autoOn} />
          <Text style={typography.body}>
            {autoOn
              ? 'Signups may be offered automatically.'
              : 'Off by default — no Signups are offered '
                + 'automatically.'}
          </Text>
        </View>
        <Text style={typography.body}>
          Shelters: {mappedNames.length
            ? mappedNames.join(', ') : 'none selected yet'}
        </Text>
        {autoOn && autoOffered ? (
          <Text style={typography.body}>
            Offered Signup: {offeredSignupText(autoOffered)} —
            waiting for the family&apos;s reply.
          </Text>
        ) : autoOn ? (
          <Text style={typography.small}>
            No Signup offered yet.
          </Text>
        ) : null}
        {autoOn ? (
          <Text style={typography.small}>
            {eligibilityText({
              eligibleFrom: autoEligibleFrom,
              lastCookingPartyDate: autoLastParty,
              subject: detail.data?.name ?? 'this family',
            })}
          </Text>
        ) : (
          <Text style={typography.small}>
            The family can also turn this on or off themselves.
            Select a nearby shelter first. This family will also
            be mapped to other nearby shelters within 10 miles,
            and Signups at those shelters are the ones offered
            automatically. They can still pick Signups
            themselves either way.
          </Text>
        )}
        {shelters.loading ? <Loading />
          : shelters.error
            ? <ErrorState message={shelters.error}
                onRetry={shelters.reload} />
            : (shelters.data ?? []).length === 0
              ? <Text style={typography.small}>
                  No shelters yet. Add a shelter first, then
                  turn on invitations.
                </Text>
              : (
                <NearbyShelterPicker shelters={shelters.data ?? []}
                  selectedId={nearbyShelter?.id}
                  subject="This family"
                  onSelect={(sh) => {
                    setNearbyShelter(sh);
                    setAutoError(undefined);
                  }} />
              )}
        {nearbyShelter ? (
          <Text style={typography.small}>
            Selected nearby shelter: {nearbyShelter.name}
            {nearbyShelter.city ? `, ${nearbyShelter.city}` : ''}
          </Text>
        ) : null}
        {autoNotice ? <Notice message={autoNotice} tone="success" /> : null}
        {autoError ? <Notice message={autoError} tone="error" /> : null}
        {autoOn ? (<>
          {nearbyShelter ? (
            <Button title="Add these shelters"
              loading={autoBusy}
              onPress={() => void toggleAutoScheduling(true)} />
          ) : null}
          <Button title="Turn off invitations" variant="secondary"
            loading={autoBusy}
            onPress={() => void toggleAutoScheduling(false)} />
        </>) : (<>
          <CheckboxRow
            label="This family agreed to volunteer invitations"
            value={autoAttested} onChange={setAutoAttested} />
          <Button title="Turn on invitations"
            disabled={(!nearbyShelter && mappedNames.length === 0)
              || !autoAttested}
            loading={autoBusy}
            onPress={() => void toggleAutoScheduling(true)} />
        </>)}
        <Text style={typography.small}>
          Invites expire in 3 days with reminders on day 1 and
          day 2. Families who have not served in the longest
          time are invited first.
        </Text>
      </Card>
      <Text style={typography.heading}>Signup history</Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : (
          <>
            {counts ? (
              <Text style={typography.small}>
                {counts.upcoming} upcoming ·{' '}
                {counts.service_records} Signups served ·{' '}
                {counts.meals_served} meals credited
              </Text>
            ) : null}
            <Text style={typography.body}>Upcoming</Text>
            {(history.data?.upcoming_shifts ?? []).length === 0
              ? <Text style={typography.small}>No upcoming Signups.</Text>
              : groupOffers(history.data!.upcoming_shifts).map((group) => (
                <HistorySignupCard key={group.key}
                  title={`${formatDate(group.date)}${
                    group.shelterNames.length
                      ? ` · ${group.shelterNames.join(' + ')}` : ''}${
                    group.totalMeals
                      ? ` · ${group.totalMeals} meals` : ''}`}
                  subtitle={group.roles
                    .map((role) => roleLabel(role))
                    .filter(Boolean).join(' · ') || undefined}
                  shiftId={group.shiftId}
                  row={group} />))}
            <Text style={typography.body}>Past</Text>
            {(() => {
              const merged = mergePastHistory(
                history.data?.past_shifts ?? [],
                history.data?.service_records ?? []);
              return (
                <>
                  {merged.served.length === 0
                    ? <Text style={typography.small}>
                        No past Signups yet.
                      </Text>
                    : merged.served.map((row) => (
                      <HistorySignupCard key={row.key}
                        title={`${formatDate(row.date)}${
                          row.shelterNames.length
                            ? ` · ${row.shelterNames.join(' + ')}`
                            : ''} · ${row.label}${
                          row.mealsCredited
                            ? ` · ${row.mealsCredited} meals credited`
                            : ''}`}
                        subtitle={row.recordCount > 1
                          ? `${row.recordCount} shelters that day, meals combined.`
                          : undefined}
                        shiftId={row.shiftId}
                        row={row} />))}
                  {merged.declined.length ? (
                    <>
                      <Text style={typography.body}>
                        Declined or cancelled
                      </Text>
                      {merged.declined.map((group) => (
                        <HistorySignupCard key={group.key}
                          title={`${formatDate(group.date)}${
                            group.shelterNames.length
                              ? ` · ${group.shelterNames.join(' + ')}`
                              : ''}`}
                          subtitle={group.roles
                            .map((role) => roleLabel(role))
                            .filter(Boolean).join(' · ') || undefined}
                          shiftId={group.shiftId}
                          row={{
                            ...group,
                            lifecycleStage:
                              group.lifecycleStage === 'cancelled'
                                ? 'cancelled' : undefined,
                            lifecycleLabel:
                              group.lifecycleStage === 'cancelled'
                                ? group.lifecycleLabel
                                : group.statuses.map((status) =>
                                  statusLabel(status))
                                  .filter(Boolean).join(' · '),
                            nextAction: null,
                          }} />))}
                    </>
                  ) : null}
                  <Text style={typography.small}>
                    {HOW_SERVICE_IS_COUNTED}
                  </Text>
                </>
              );
            })()}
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
        New volunteers
        are phone-only: no account is created. Each gets a WhatsApp
        welcome and can reply LEAVE or STOP to opt out.
      </Text>
      <Button title="Pick a CSV file" variant="secondary" onPress={pickFile} />
      <TextField label="…or paste CSV here (optional)" value={csv} onChangeText={(v) => {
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
              onPress={() => navigation.navigate('Volunteers',
                { filter: 'same_phone' })} />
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
                onPress={() => navigation.navigate('Volunteers',
                { filter: 'welcome_waiting' })} />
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

