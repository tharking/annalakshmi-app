import React, { useEffect, useState } from 'react';
import { displayName, isUnnamed } from '../utils/displayName';
import { Image, Modal, Pressable, Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api, ApiError } from '../api/client';
import type {
  HomeLifecycleItem, Id, Recognition, ShiftApplication, ShiftQueueItem,
  ShiftRole,
  SignupExceptionKind,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, FilterRow,
  Loading, Notice, Screen, TextField, TextLink, ToggleRow,
} from '../components/ui';
import { GenerateSignupsButton } from '../components/GenerateSundays';
import { FamilyAvatar } from '../components/ProfilePicture';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, radius, spacing, typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { statusLabel } from '../utils/labels';
import { picsSharedLine, waitingStageLabel } from '../utils/picsLabel';
import { inviteShareBlurb } from '../utils/inviteShareBlurb';
import { shareOrCopy } from '../utils/share';
import { openSignup } from '../utils/openSignup';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

export interface PoolFamily {
  id: Id; name: string;
  /** Short mapping hint relative to the shelter in view, e.g.
   * "preferred here", "mapped to Porchlight", "left this shelter". */
  detail?: string;
  /** Actively mapped to the shelter in view. */
  mappedHere: boolean;
  /** Fairness at assign time (see useVolunteerPool). */
  servicesLast12m?: number;
  lastServed?: string | null;
  upcomingAssignments?: number;
  fairnessLabel: string;
  /** No real name yet: shown for context, never assignable. */
  placeholder: boolean;
  /** Members, joined date, mapped shelters — tells same-named
   * (or unnamed) families apart without phone/email. */
  distinguish?: string;
  memberNames?: string[];
  memberPhones?: string[];
  mainShelterName?: string;
  autoOn?: boolean;
  /** Primary adult's profile picture; null = character bubble. */
  avatarUrl?: string | null;
}

const fairnessLabelFor = (services?: number, lastServed?: string | null,
  upcoming?: number, extra?: { target?: number;
    prefers?: boolean }) => [
  services === undefined ? null
    : services === 0 ? 'not served in 12 mo'
    : `${services} served in 12 mo${extra?.target ? ` of ${extra.target}/yr` : ''}`,
  lastServed ? `last ${formatDate(lastServed)}` : 'never served',
  upcoming ? `${upcoming} upcoming` : null,
  extra?.prefers ? 'prefers this shelter' : null,
].filter(Boolean).join(' · ');

/**
 * Families an organizer can assign or map from, with fairness shown
 * at assign time. Fairness fields come from the API when present
 * (member rows / application rows); otherwise they are computed
 * from what is available: awards (services in 12 mo, last served)
 * plus the Signups list (past assignments, upcoming assignments).
 * Within each mapping rank, families due a turn sort first:
 * fewest served in 12 mo, then longest since last served.
 */
export function useVolunteerPool(shelterId: Id) {
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const result = useAsync(async (): Promise<PoolFamily[]> => {
    if (!slug) return [];
    const [members, awards, shifts] = await Promise.all([
      api.programMembers(slug),
      api.awards(undefined, slug).catch(() => []),
      api.shifts(slug).catch(() => []),
    ]);
    const awardByFamily = new Map((awards ?? [])
      .filter((a) => a.family_id)
      .map((a) => [String(a.family_id), a]));
    const today = localTodayISO();
    const yearAgo = new Date(`${today}T00:00:00`);
    yearAgo.setFullYear(yearAgo.getFullYear() - 1);
    const yearAgoISO = yearAgo.toISOString().slice(0, 10);
    const computed = new Map<string, {
      served12m: number; lastServed?: string; upcoming: number;
    }>();
    for (const s of shifts ?? []) {
      if (s.status === 'cancelled' || s.lifecycle_stage === 'cancelled'
        || !s.date) continue;
      const ids = [s.cook_family?.id, s.delivery_family?.id]
        .filter(Boolean).map(String);
      for (const id of new Set(ids)) {
        const row = computed.get(id)
          ?? { served12m: 0, lastServed: undefined, upcoming: 0 };
        if (String(s.date) >= today) row.upcoming += 1;
        else {
          if (String(s.date) >= yearAgoISO) row.served12m += 1;
          if (!row.lastServed || String(s.date) > row.lastServed) {
            row.lastServed = String(s.date);
          }
        }
        computed.set(id, row);
      }
    }
    const ranked = members.flatMap((m) => {
      const id = m.family_id ?? m.family?.id;
      if (!id) return [];
      const mappings = m.shelter_mappings ?? [];
      const here = mappings.find(
        s => String(s.shelter_id) === String(shelterId));
      const elsewhere = mappings.filter(
        s => s.is_active && String(s.shelter_id) !== String(shelterId));
      let rank = 3;
      let detail: string | undefined;
      const mainHere = Boolean(here?.is_main_shelter || here?.is_main);
      if (mainHere && m.auto_scheduling_on) {
        rank = 0; detail = 'main shelter, auto-scheduling on';
      } else if (mainHere) {
        rank = 1; detail = 'main shelter here';
      } else if (here?.is_active) {
        rank = 2; detail = 'joined this shelter';
      } else if (here) {
        rank = 5; detail = 'left this shelter';
      } else if (elsewhere.length) {
        detail = `joined ${elsewhere.map(s => s.shelter_name).join(', ')}`;
      }
      const award = awardByFamily.get(String(id));
      const calc = computed.get(String(id));
      const servicesLast12m = m.fairness?.services_last_12m
        ?? m.fairness?.services_12m ?? m.services_last_12m
        ?? award?.services_last_12m ?? calc?.served12m ?? 0;
      const lastServed = m.fairness?.last_served ?? m.last_served
        ?? award?.last_served ?? calc?.lastServed ?? null;
      const upcomingAssignments = m.upcoming_assignments
        ?? (m.fairness?.has_upcoming_accepted_shift ? 1 : undefined)
        ?? calc?.upcoming ?? 0;
      const rawName = m.family_name ?? m.family?.name ?? 'Family';
      const distinguish = [
        m.family?.member_count
          ? `${m.family.member_count} member${m.family.member_count === 1 ? '' : 's'}` : '',
        m.created_at ? `joined ${formatDate(m.created_at.slice(0, 10))}` : '',
        mappings.filter((x) => x.is_active).length
          ? `joined: ${mappings.filter((x) => x.is_active)
            .map((x) => x.shelter_name).join(', ')}` : 'no shelter joined yet',
      ].filter(Boolean).join(' · ');
      return [{
        rank,
        family: {
          id, name: rawName,
          placeholder: isUnnamed(rawName), distinguish,
          detail, mappedHere: Boolean(here?.is_active),
          memberNames: m.member_names ?? [],
          memberPhones: m.member_phones ?? [],
          mainShelterName: mappings.find(
            (x) => x.is_main_shelter || x.is_main)?.shelter_name,
          autoOn: Boolean(m.auto_scheduling_on),
          avatarUrl: m.family?.avatar_url ?? null,
          servicesLast12m, lastServed, upcomingAssignments,
          fairnessLabel: m.fairness_note
            ?? fairnessLabelFor(servicesLast12m, lastServed, upcomingAssignments, {
              target: m.fairness?.target_services_per_year,
              prefers: m.fairness?.prefers_this_shelter,
            }),
        } as PoolFamily,
      }];
    });
    ranked.sort((a, b) => a.rank - b.rank
      || Number(a.family.placeholder) - Number(b.family.placeholder)
      || (a.family.servicesLast12m ?? 0) - (b.family.servicesLast12m ?? 0)
      || String(a.family.lastServed ?? '').localeCompare(
        String(b.family.lastServed ?? ''))
      || a.family.name.localeCompare(b.family.name));
    return ranked.map((r) => r.family);
  }, [slug, shelterId]);
  return {
    ...result,
    note: 'Fair turns first: within each group, families who served least in the last 12 months are listed first. Counts come from the API when sent, otherwise from awards + Signups.',
  };
}

/** Delete a Signup, honouring the confirmed-assignment guard: a 409
 * means confirmed families exist; force only after explicit confirm. */
export async function deleteShiftWithGuard(shiftId: Id): Promise<boolean> {
  const ok = await confirmAction('Delete this Signup?',
    'The Signup, its asks to serve and Signup invitations will be removed.', 'Delete Signup');
  if (!ok) return false;
  try {
    await api.deleteShift(shiftId);
    return true;
  } catch (e) {
    if (e instanceof ApiError && e.status === 409
      && /confirmed/i.test(e.message)) {
      const force = await confirmAction('Confirmed assignments exist',
        `${e.message}\n\nForce-delete cancels assignments, party, delivery and asks to serve, and notifies the families.`,
        'Force delete');
      if (!force) return false;
      await api.deleteShift(shiftId, true);
      return true;
    }
    throw e;
  }
}

type Section = 'Signups' | 'asks to serve' | 'volunteers' | 'menus' | 'closure';

/** Organizer (own shelter) / organizer shelter management. */
export function ShelterManageScreen(
  { route }: { route: { params: { shelterId: Id; shelterName?: string;
    section?: Section } } },
) {
  const navigation = useNav();
  const { shelterId, shelterName } = route.params;
  const [section, setSection] = useState<Section>(
    route.params.section ?? 'Signups');
  // A deep link (e.g. Home attention) can land here while the screen
  // is already mounted: follow its exact section.
  useEffect(() => {
    if (route.params.section) setSection(route.params.section);
  }, [route.params.section]);
  const sections: [Section, string][] = [
    ['Signups', 'Signups'], ['asks to serve', 'Asks to serve'],
    ['volunteers', 'Volunteers'], ['menus', 'Menus'],
    ['closure', 'Closure'],
  ];
  return (
    <Screen>
      <Text style={typography.title}>{shelterName ?? 'Shelter'}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {sections.map(([key, label]) => (
          <Chip key={key} label={label} selected={section === key}
            onPress={() => setSection(key)} />
        ))}
        <Chip label="Thank-you posts" onPress={() => navigation.navigate(
          'RecognitionQueue', { shelterId, shelterName })} />
        <Chip label="Edit shelter" onPress={() => navigation.navigate(
          'ShelterEdit', { shelterId })} />
      </View>
      {section === 'Signups' ? <ShiftsSection shelterId={shelterId} /> : null}
      {section === 'asks to serve'
        ? <ApplicationsSection shelterId={shelterId} /> : null}
      {section === 'volunteers'
        ? <VolunteersSection shelterId={shelterId} /> : null}
      {section === 'menus' ? <MenusSection shelterId={shelterId} /> : null}
      {section === 'closure'
        ? <ShelterClosureSection shelterId={shelterId}
            shelterName={shelterName} /> : null}
    </Screen>
  );
}

/** Shelter closed / renovation: cancel upcoming Signups (families
 * notified) and deactivate until reopened in Edit shelter. */
function ShelterClosureSection({ shelterId, shelterName }: {
  shelterId: Id; shelterName?: string;
}) {
  const navigation = useNav();
  const shelter = useAsync(() => api.shelter(shelterId), [shelterId]);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const reopen = async () => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.updateShelter(shelterId, { is_active: true });
      setNotice(`${shelterName ?? 'Shelter'} reopened. Generate Signups or add volunteers next.`);
      await shelter.reload();
    } catch (e) { setError(errText(e, 'Could not reopen the shelter.')); }
    finally { setBusy(false); }
  };
  const close = async () => {
    const ok = await confirmAction(
      `Close ${shelterName ?? 'this shelter'}?`,
      'Upcoming Signups here will be cancelled and assigned families '
      + 'notified. The shelter is closed (hidden from signup and '
      + 'scheduling) until an organizer reopens it here in Manage. '
      + 'Past Signups and history stay.',
      'Close shelter');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.shelterClosure(shelterId, note);
      setNotice(
        `${result.shelter_name} closed. `
        + `${result.cancelled_count} upcoming Signup(s) cancelled.`);
    } catch (e) {
      setError(errText(e, 'Could not close the shelter.'));
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Shelter closure</Text>
      <Text style={typography.body}>
        Use this when the shelter closes or renovates. For one Signup
        only, open that Signup and use Shelter closed that Signup.
      </Text>
      <TextField label="Reason (optional, kept in shelter notes)"
        value={note} onChangeText={setNote}
        placeholder="e.g. Renovation until March" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {shelter.data?.is_active === false ? (<>
        <Notice message="This shelter is closed. Reopen it to take Signups again." />
        <Button title="Reopen shelter" loading={busy}
          onPress={() => void reopen()} />
        <GenerateSignupsButton shelterId={shelterId}
          shelterName={shelterName} />
        <Button title="Add volunteers" variant="secondary"
          onPress={() => navigation.navigate('Volunteers')} />
      </>) : (
        <Button title="Close shelter and cancel upcoming Signups"
          variant="danger" loading={busy} onPress={() => void close()} />
      )}
      <Button title="Edit shelter" variant="ghost"
        onPress={() => navigation.navigate('ShelterEdit', { shelterId })} />
    </Card>
  );
}

function ShiftsSection({ shelterId }: { shelterId: Id }) {
  const navigation = useNav();
  const [date, setDate] = useState('');
  const [meals, setMeals] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const add = async () => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date.trim())) {
      setError('Enter the Signup date as YYYY-MM-DD.'); return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const shift = await api.createShift({
        shelter_id: shelterId, date: date.trim(),
        ...(meals.trim() ? { meals_needed: Number(meals) } : {}),
      });
      setNotice(`Signup added for ${formatDate(shift.date)}. It inherits the shelter menu.`);
      setDate(''); setMeals('');
      openSignup(navigation, shift.id, 'invites');
    } catch (e) { setError(errText(e, 'Could not add that Signup.')); }
    finally { setBusy(false); }
  };
  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Signups</Text>
      <Text style={typography.small}>
        This shelter&apos;s Signups live in the one Signups list,
        filtered to this shelter. Tap a Signup there to assign,
        reassign, review asks, or delete it.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="See this shelter's Signups"
        onPress={() => navigation.navigate('Tabs', {
          screen: 'Shifts',
          params: { filter: 'all', shelterId: String(shelterId) },
        })} />
      <GenerateSignupsButton shelterId={shelterId} />
      <Card>
        <Text style={typography.heading}>Add a Signup</Text>
        <TextField required label="Date (YYYY-MM-DD)" value={date} onChangeText={setDate}
          autoCapitalize="none" placeholder="2026-12-27" />
        <TextField label="Meals needed (optional, defaults to shelter)" value={meals}
          onChangeText={setMeals} keyboardType="number-pad" />
        <Button title="Add Signup" variant="secondary" onPress={add} loading={busy} />
      </Card>
    </View>
  );
}

function ApplicationCard({ application, fairnessLabel, onDone }: {
  application: ShiftApplication; fairnessLabel?: string;
  onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const act = async (approve: boolean) => {
    const ok = await confirmAction(
      approve ? 'Approve and assign?' : 'Say no to this family?',
      approve
        ? `${application.family?.name ?? 'This family'} will be assigned and messaged on WhatsApp. Other waiting asks for a filled job will close.`
        : `${application.family?.name ?? 'This family'} will not be assigned this Signup.`,
      approve ? 'Approve and assign' : 'Say no');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      if (approve) await api.approveApplication(application.id);
      else await api.rejectApplication(application.id);
      await onDone();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.body}>{application.family?.name ?? 'Family'}</Text>
      <Text style={typography.small}>
        {formatDate(application.shift_date)}
        {application.shelter_name ? ` · ${application.shelter_name}` : ''}
        {' · '}{application.role === 'cook_delivery' ? 'Cook + delivery' : application.role === 'cook' ? 'Cook' : 'Delivery'} · {application.status === 'pending' ? 'Waiting' : application.status}
      </Text>
      <Text style={typography.small}>
        Fair turn: {application.fairness_note ?? fairnessLabel
          ?? (application.fairness || application.services_last_12m !== undefined
            ? fairnessLabelFor(
              application.fairness?.services_last_12m
                ?? application.fairness?.services_12m
                ?? application.services_last_12m,
              application.fairness?.last_served ?? application.last_served,
              application.fairness?.has_upcoming_accepted_shift ? 1 : 0,
              { target: application.fairness?.target_services_per_year,
                prefers: application.fairness?.prefers_this_shelter })
            : 'service count not available yet')}
      </Text>
      {application.message
        ? <Text style={typography.small}>“{application.message}”</Text> : null}
      {application.rejection_reason
        ? <Text style={typography.small}>{application.rejection_reason}</Text> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="View Signup" variant="ghost"
        onPress={() => openSignup(navigation, application.shift,
          'invites')} />
      {application.status === 'pending' ? (
        <>
          <Button title="Approve and assign" loading={busy}
            onPress={() => void act(true)} />
          <Button title="Say no" variant="danger" disabled={busy}
            onPress={() => void act(false)} />
        </>
      ) : null}
    </Card>
  );
}

function ApplicationsSection({ shelterId }: { shelterId: Id }) {
  const navigation = useNav();
  const pool = useVolunteerPool(shelterId);
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const applications = useAsync(async () => {
    const shifts = await api.shifts(slug, { shelter: shelterId });
    const upcoming = shifts
      .filter(s => s.status !== 'completed' && s.status !== 'cancelled')
      .slice(0, 30);
    const lists = await Promise.all(
      upcoming.map(s => api.shiftApplications(s.id, 'pending')
        .catch(() => [] as ShiftApplication[])));
    return lists.flat();
  }, [slug, shelterId]);
  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Pending asks to serve</Text>
      <Text style={typography.small}>
        Applying never auto-assigns. Approving assigns the job and
        closes other pending asks to serve for a now-filled job.
      </Text>
      {applications.loading ? <Loading />
        : applications.error
          ? <ErrorState message={applications.error} onRetry={applications.reload} />
          : (applications.data ?? []).length === 0
            ? <EmptyState title="No pending asks to serve"
                message="Volunteer asks to serve for this shelter's open Signups will appear here. Assign a family from Signups instead."
                actionTitle="See open Signups"
                onAction={() => navigation.navigate('Tabs', {
                  screen: 'Shifts',
                  params: { filter: 'open', shelterId: String(shelterId) },
                })} />
            : (applications.data ?? []).map((a) => (
              <ApplicationCard key={String(a.id)} application={a}
                fairnessLabel={(pool.data ?? []).find(
                  (f) => String(f.id) === String(a.family?.id))?.fairnessLabel}
                onDone={applications.reload} />))}
    </View>
  );
}

function VolunteersSection({ shelterId }: { shelterId: Id }) {
  const navigation = useNav();
  const mappings = useAsync(
    () => api.shelterVolunteers(shelterId), [shelterId]);
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  const rows = (mappings.data ?? []).filter((m) => m.is_active !== false);
  const mainRows = rows.filter(
    (m) => m.is_main_shelter || m.is_main);
  const joinedRows = rows.filter(
    (m) => !(m.is_main_shelter || m.is_main));
  const matches = (m: (typeof rows)[number]) => {
    const q = query.trim().toLowerCase();
    return !q || displayName(m.family_name).toLowerCase().includes(q);
  };
  const row = (m: (typeof rows)[number], main: boolean) => (
    <Card key={String(m.id)}>
      <Text style={typography.body}>{displayName(m.family_name)}</Text>
      <Text style={typography.small}>
        {main ? 'Main shelter here' : 'Joined this shelter'}
      </Text>
      {m.fairness ? (
        <Text style={typography.small}>
          Fair turn: {fairnessLabelFor(
            m.fairness.services_last_12m ?? m.fairness.services_12m,
            m.fairness.last_served,
            m.fairness.has_upcoming_accepted_shift ? 1 : 0,
            { target: m.fairness.target_services_per_year,
              prefers: m.fairness.prefers_this_shelter })}
        </Text>
      ) : null}
      <Button title={`Open ${displayName(m.family_name)}`}
        variant="secondary"
        onPress={() => navigation.navigate('VolunteerDetail',
          { familyId: m.family })} />
    </Card>
  );
  const visibleMain = mainRows.filter(matches);
  const visibleJoined = joinedRows.filter(matches);
  const cap = showAll ? 1000 : 10;
  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Main-shelter families</Text>
      <Text style={typography.small}>
        Read-only. A family gets automatic Signup offers only when
        this is their main shelter and auto-scheduling is on. That
        is set on the family page, so there are no switches here to
        disagree with it.
      </Text>
      <TextField label="Search families" value={query}
        onChangeText={setQuery} placeholder="Type a name"
        autoCapitalize="none" />
      {mappings.loading ? <Loading />
        : mappings.error ? <ErrorState message={mappings.error} onRetry={mappings.reload} />
        : (<>
          {visibleMain.length === 0
            ? <EmptyState title="No main-shelter families yet"
                message="Set a family's main shelter on their page in Volunteers, then turn on auto-scheduling." />
            : visibleMain.slice(0, cap).map((m) => row(m, true))}
          {visibleJoined.length ? (<>
            <Text style={typography.heading}>Also joined here</Text>
            {visibleJoined.slice(0, cap).map((m) => row(m, false))}
          </>) : null}
          {visibleMain.length + visibleJoined.length > 10 ? (
            <Button title={showAll ? 'Show fewer' : 'Show more'}
              variant="secondary" onPress={() => setShowAll(!showAll)} />
          ) : null}
        </>)}
    </View>
  );
}

function MenusSection({ shelterId }: { shelterId: Id }) {
  const selections = useAsync(
    () => api.shelterMenus(shelterId), [shelterId]);
  const library = useAsync(() => api.menus());
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (key: string, fn: () => Promise<unknown>, done: string) => {
    setBusyId(key); setError(undefined); setNotice(undefined);
    try { await fn(); setNotice(done); await selections.reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };
  const selectedIds = new Set(
    (selections.data ?? []).map(s => String(s.menu_item)));

  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Shelter menu</Text>
      <Text style={typography.small}>
        Selected from the shared menu list. New Signups inherit this
        menu; serves can be changed for this shelter.
      </Text>
      {selections.loading ? <Loading />
        : selections.error
          ? <ErrorState message={selections.error} onRetry={selections.reload} />
          : (selections.data ?? []).length === 0
            ? <EmptyState title="No menu selected yet"
                message="Next: add items from the menu list below — new Signups inherit them." />
            : (selections.data ?? []).map(s => (
              <Card key={String(s.id)}>
                <Text style={typography.body}>
                  {s.menu_item_detail?.name ?? 'Menu item'}
                </Text>
                <Text style={typography.small}>
                  {s.menu_item_detail?.category ?? ''}
                  {s.effective_serves ? ` · serves about ${s.effective_serves}` : ''}
                  {s.serves_override ? ` (override; library ${s.menu_item_detail?.serves ?? '—'})` : ''}
                </Text>
                {s.menu_item_detail?.description
                  ? <Text style={typography.small}>{s.menu_item_detail.description}</Text> : null}
                <TextField label="Serves for this shelter (optional, blank = menu list serves)"
                  value={overrides[String(s.id)]
                    ?? (s.serves_override ? String(s.serves_override) : '')}
                  onChangeText={(v) => setOverrides(
                    (o) => ({ ...o, [String(s.id)]: v }))}
                  keyboardType="number-pad" />
                <Button title="Save" variant="secondary"
                  disabled={busyId === String(s.id)}
                  onPress={() => void act(String(s.id), () => {
                    const raw = (overrides[String(s.id)] ?? (s.serves_override ? String(s.serves_override) : '')).trim();
                    if (raw && (!Number.isFinite(Number(raw)) || Number(raw) <= 0)) throw new Error('Serves must be a positive number, or blank.');
                    return api.updateShelterMenu(shelterId, s.id, {
                      serves_override: raw ? Number(raw) : null,
                    });
                  }, 'Serves saved.')} />
                <Button title="Remove from shelter menu" variant="danger"
                  disabled={busyId === String(s.id)}
                  onPress={() => void act(String(s.id),
                    () => api.removeShelterMenu(shelterId, s.id),
                    'Removed from this shelter menu.')} />
              </Card>))}
      <Text style={typography.heading}>Menu list</Text>
      {library.loading ? <Loading />
        : library.error ? <ErrorState message={library.error} onRetry={library.reload} />
        : (library.data ?? []).length === 0
          ? <EmptyState title="Menu list is empty"
              message="Next: open a Signup's menu and add a menu item there; it joins this list for everyone." />
          : (library.data ?? []).map((m) => (
            <Card key={String(m.id)}>
              <Text style={typography.body}>{m.name ?? 'Menu'}</Text>
              <Text style={typography.small}>
                {m.category ?? ''}{m.serves ? ` · serves about ${m.serves}` : ''}
                {m.allergens ? ` · allergens: ${m.allergens}` : ''}
              </Text>
              {selectedIds.has(String(m.id))
                ? <Chip label="On this shelter menu" selected />
                : (
                  <Button title="Add to shelter menu" variant="secondary"
                    disabled={busyId === String(m.id)}
                    onPress={() => void act(String(m.id),
                      () => api.addShelterMenu(shelterId, { menu_item_id: m.id }),
                      `${m.name ?? 'Menu item'} added.`)} />
                )}
            </Card>))}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </View>
  );
}


const inviteRoleLabel = (role?: string | null) => ({
  cook: 'Host', contributor: 'Contributor', delivery: 'Delivery',
  cook_delivery: 'Any role',
}[role ?? ''] ?? 'Any role');

const inviteSourceLabel = (source?: string | null) => ({
  organizer: 'organizer invite', auto: 'auto invite',
  link: 'invite link', manual: 'signed up themselves',
}[source ?? ''] ?? 'invite');

const inviteStatusLabel = (row: { status: string;
  terminal_reason?: string | null }) => (
  row.status === 'pending' ? 'Pending'
    : row.status === 'accepted' ? 'Accepted'
    : row.terminal_reason === 'skipped' ? 'Skipped'
    : row.terminal_reason === 'alternate_taken'
      ? 'Took another date'
      : row.status === 'expired' ? 'Invite expired'
      : row.status === 'declined' ? 'Declined'
      : 'Cancelled');

type InviteRoleKey = 'cook' | 'delivery' | 'contributor' | 'any';

/** Unified invite/assign (Kamal, Dec 28 2026): pick families
 * once, then choose the outcome — Invite (family confirms) or
 * Assign (confirmed now, family notified). One header, status
 * chips, one-tap share link, role chips once, one family list,
 * sticky Invite/Assign bar. Management (menu, exceptions,
 * delete, turn off shared link) lives behind More options;
 * unassign is a tap on the filled role chip. */
export function ShiftManageScreen(
  { route }: { route: { params: { shiftId: Id } } },
) {
  const navigation = useNav();
  const { shiftId } = route.params;
  const shift = useAsync(() => api.shift(shiftId), [shiftId]);
  const shelterId = shift.data?.shelter?.id;
  const pool = useVolunteerPool(shelterId ?? '');
  const applications = useAsync(
    () => api.shiftApplications(shiftId), [shiftId]);
  const invites = useAsync(() => api.shiftInvites(shiftId), [shiftId]);
  const [role, setRole] = useState<InviteRoleKey>('cook');
  const [roleTouched, setRoleTouched] = useState(false);
  const [groupNearby, setGroupNearby] = useState(true);
  const [groupOpen, setGroupOpen] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [lookup, setLookup] = useState('');
  const [showAllSuggestions, setShowAllSuggestions] = useState(false);
  const [pendingOpen, setPendingOpen] = useState(false);
  const [asksOpen, setAsksOpen] = useState(false);
  const [contributorsOpen, setContributorsOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [exceptionsOpen, setExceptionsOpen] = useState(false);
  const [sharedLinkId, setSharedLinkId] = useState<Id | undefined>();
  const [busy, setBusy] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  // Default to the job that is actually open: host filled means
  // the organizer came to fill delivery (and vice versa). Never
  // override a role the organizer picked themselves.
  const loadedCook = shift.data?.cook_family?.id;
  const loadedDelivery = shift.data?.delivery_family?.id;
  const loadedContributors =
    (shift.data?.contributor_family_ids ?? []).length;
  useEffect(() => {
    if (roleTouched || !shift.data) return;
    setRole(!loadedCook ? 'cook'
      : !loadedDelivery ? 'delivery'
      : loadedContributors < 8 ? 'contributor' : 'any');
  }, [roleTouched, shift.data, loadedCook, loadedDelivery,
    loadedContributors]);

  const reloadAll = async () => {
    await shift.reload();
    await invites.reload();
    await applications.reload();
    await pool.reload();
  };

  if (shift.loading) return <Screen><Loading /></Screen>;
  if (shift.error || !shift.data) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={shift.reload} /></Screen>;
  }
  const s = shift.data;
  const future = String(s.date) >= localTodayISO();
  const shelterName = s.shelter?.name ?? 'this shelter';
  const soloMeals = s.meals_needed ?? 0;
  const contributorCount = (s.contributor_family_ids ?? []).length;
  const contributorNames = (s.contributors ?? [])
    .filter((c) => c.role === 'contributor')
    .map((c) => displayName(c.family_name ?? c.name));
  const seatsLeft = Math.max(0, 8 - contributorCount);
  const hostOpen = !s.cook_family;
  const deliveryOpen = !s.delivery_family;
  const sameFamilyBothJobs = Boolean(s.cook_family && s.delivery_family
    && String(s.cook_family.id) === String(s.delivery_family.id));

  // Nearby-group preview: what grouping would add on top of this
  // shelter alone. Grouping only actually happens on the first
  // team join (backend rule), so the toggle only shows then.
  const preview = s.nearby_group_preview ?? undefined;
  const previewShelters = preview?.shelters ?? [];
  const isThisShelter = (g: (typeof previewShelters)[number]) =>
    String(g.shift_id) === String(s.id)
    || (s.shelter?.id !== undefined
      && String(g.shelter_id) === String(s.shelter.id));
  const addedShelters = previewShelters.filter((g) => !isThisShelter(g));
  const addedMeals = preview?.added_meals
    ?? addedShelters.reduce((sum, g) => sum + (g.meals_needed ?? 0), 0);
  const groupedMeals = preview?.total_meals ?? (soloMeals + addedMeals);
  const groupedCount = Math.max(preview?.shelter_count ?? 0,
    addedShelters.length + 1);
  const groupingAdds = addedShelters.length > 0 && addedMeals > 0;
  const noTeamYet = hostOpen && deliveryOpen && contributorCount === 0;
  const groupingApplies = future && groupingAdds && noTeamYet
    && !s.linked_shifts?.length;
  const alreadyGrouped = Boolean(s.linked_shifts?.length);
  const totalMeals = alreadyGrouped && s.total_meals
    ? s.total_meals
    : groupingApplies && groupNearby ? groupedMeals : soloMeals;
  const totalShelters = alreadyGrouped
    ? (s.linked_shifts?.length ?? 0) + 1
    : groupingApplies && groupNearby ? groupedCount : 1;
  const basisLabel = (basis?: string | null) => (
    basis === 'distance' ? 'nearby'
      : basis === 'city_area' ? 'same city/area'
      : basis ? basis.replace(/_/g, ' ') : '');
  const previewLine = (g: (typeof previewShelters)[number]) => [
    `${g.name} (${g.meals_needed} meals`,
    [g.area, g.city].filter(Boolean).join(', '),
    g.distance_miles !== undefined && g.distance_miles !== null
      ? `${g.distance_miles} miles away` : '',
    basisLabel(g.basis),
  ].filter(Boolean).join(' · ') + ')';

  const inviteData = invites.data;
  const rows = inviteData?.invites ?? [];
  const pending = rows.filter((r) => r.status === 'pending');
  const declined = rows.filter((r) => ['declined', 'expired',
    'cancelled'].includes(r.status));
  const terminalIds = new Set(declined.map((r) => String(r.family_id)));
  const pendingIds = new Set(pending.map((r) => String(r.family_id)));
  const acceptedIds = new Set(rows.filter((r) => r.status === 'accepted')
    .map((r) => String(r.family_id)));
  const pendingAsks = (applications.data ?? [])
    .filter((a) => a.status === 'pending');
  const poolById = new Map((pool.data ?? [])
    .map((f) => [String(f.id), f]));
  const selectedFamilies = [...selected].map((id) => ({
    id,
    name: poolById.get(id)?.name
      ?? rows.find((r) => String(r.family_id) === id)?.family_name
      ?? (inviteData?.suggestions ?? [])
        .find((r) => String(r.family_id) === id)?.family_name
      ?? (inviteData?.next_auto_candidates ?? [])
        .find((r) => String(r.family_id) === id)?.family_name
      ?? 'A family',
  }));
  const overrideSelected = [...selected]
    .some((id) => terminalIds.has(id));
  const roleLabel = inviteRoleLabel(
    role === 'any' ? 'cook_delivery' : role);
  const apiRole: ShiftRole = role === 'any' ? 'cook_delivery' : role;

  const toggleSelected = (id: string) => setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const act = async (fn: () => Promise<unknown>, done: string,
    confirm?: [string, string, string]) => {
    if (confirm && !(await confirmAction(...confirm))) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await fn();
      setNotice(done);
      await reloadAll();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  const unassign = (slot: 'cook' | 'delivery') => {
    const family = slot === 'cook' ? s.cook_family : s.delivery_family;
    const name = displayName(family?.name, 'The assigned family');
    const job = slot === 'cook' ? 'host' : 'delivery';
    void act(() => api.unassignShift(shiftId, slot),
      slot === 'cook'
        ? 'Host job freed.' : 'Delivery job freed.',
      [`Unassign ${name} as ${job}?`,
        `${name} will no longer ${slot === 'cook' ? 'cook' : 'deliver'} `
        + `for ${shelterName} on ${formatDate(s.date)}. `
        + (sameFamilyBothJobs
          ? `They keep the ${slot === 'cook' ? 'delivery' : 'host'} job. `
          : '')
        + 'They will be messaged on WhatsApp about the change.',
        `Unassign ${job}`]);
  };

  const shareLink = async () => {
    setSharing(true); setError(undefined); setNotice(undefined);
    try {
      const link = await api.shareShiftInviteLink(shiftId);
      setSharedLinkId(link.id);
      const blurb = inviteShareBlurb({
        shelterName, date: s.date, meals: soloMeals,
        hostOpen, deliveryOpen, contributorOpen: seatsLeft > 0,
        url: link.url,
      });
      const result = await shareOrCopy(blurb);
      if (result === 'copied') {
        setNotice('Invitation copied. Paste it anywhere to share.');
      } else if (result === 'failed') {
        setError('Sharing did not open. Try again.');
      }
    } catch (e) {
      setError(errText(e, 'The invitation link was not created.'));
    } finally { setSharing(false); }
  };

  const turnOffSharedLink = () => {
    if (sharedLinkId === undefined) return;
    void act(async () => {
      await api.revokeInviteLink(sharedLinkId);
      setSharedLinkId(undefined);
    }, 'Shared link turned off. Anyone holding it can no longer '
      + 'join through it.',
    ['Turn off shared link?',
      'Anyone holding the link will no longer be able to join '
      + 'through it. Sharing again creates a fresh link.',
      'Turn off link']);
  };

  const sendInvites = async () => {
    if (!selected.size) return;
    const over = (inviteData?.pending_count ?? 0) + selected.size
      > (inviteData?.pending_target ?? 3);
    const ok = await confirmAction(
      `Invite ${selected.size} `
      + `${selected.size === 1 ? 'family' : 'families'} as ${roleLabel}?`,
      'Invite means the family confirms: each family gets a '
      + 'WhatsApp invite (or an in-app invite if WhatsApp is off '
      + 'for them) and can accept, choose a different role, pick '
      + 'another date, or skip. Invites expire in 3 days with '
      + 'reminders on day 1 and day 2.'
      + (groupingApplies
        ? groupNearby
          ? `\n\nInclude nearby shelters is on: the first family `
            + `to accept also takes the nearby shelters, `
            + `${groupedMeals} meals total across ${groupedCount} `
            + 'shelters.'
          : `\n\nInclude nearby shelters is off, but that only `
            + 'controls Assign: an invited family who accepts '
            + 'first is still grouped with the nearby shelters '
            + `(${groupedMeals} meals total). Use Assign if `
            + 'this shelter must stay alone.'
        : '')
      + (overrideSelected
        ? '\n\nIncludes a family whose earlier invite declined '
          + 'or expired; you looked them up and selected them, so '
          + 'they will be invited again.'
        : '')
      + (over
        ? `\n\nThis takes pending invites past `
          + `${inviteData?.pending_target ?? 3} for this Signup. `
          + 'That is allowed; more families may reply than there '
          + 'are open jobs, and the first to confirm gets the job.'
        : ''),
      'Send invites');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.inviteFamilies(
        shiftId, [...selected], apiRole, overrideSelected);
      setSelected(new Set()); setLookup('');
      setNotice(
        `${result.created_count ?? 0} invite(s) sent.`
        + (result.warning ? ` ${result.warning}` : '')
        + (result.skipped?.length
          ? ` Skipped ${result.skipped.length} (already invited, `
            + 'blocked, or serving that date).'
          : ''));
      await reloadAll();
    } catch (e) {
      setError(errText(e, 'Invites were not sent.'));
    } finally { setBusy(false); }
  };

  const assignHint = role === 'any'
    ? 'Pick a role to assign'
    : role === 'contributor'
      ? seatsLeft === 0
        ? 'Contributor seats are full (8 of 8)'
        : selected.size > seatsLeft
          ? `Pick up to ${seatsLeft} `
            + `${seatsLeft === 1 ? 'family' : 'families'} to assign `
            + 'as contributors'
          : undefined
      : selected.size !== 1
        ? `Pick 1 family to assign as ${roleLabel}`
        : undefined;
  const canAssign = future && selected.size > 0 && !assignHint && !busy;

  const assignSelected = async () => {
    if (!canAssign) return;
    const names = selectedFamilies
      .map((f) => displayName(f.name)).join(', ');
    const replaced = role === 'cook' && s.cook_family
      && String(s.cook_family.id) !== selectedFamilies[0]?.id
      ? s.cook_family
      : role === 'delivery' && s.delivery_family
        && String(s.delivery_family.id) !== selectedFamilies[0]?.id
        ? s.delivery_family : undefined;
    const groupingLine = alreadyGrouped
      ? `Grouped Signup: ${totalMeals} meals total across `
        + `${totalShelters} shelters.`
      : groupingApplies
        ? groupNearby
          ? `Include nearby shelters is on: ${groupedMeals} meals `
            + `total across ${groupedCount} shelters (`
            + `${shelterName} ${soloMeals} meals`
            + addedShelters.map((g) => ` + ${previewLine(g)}`).join('')
            + ').'
          : `Include nearby shelters is off: ${shelterName} alone, `
            + `${soloMeals} meals. Nearby shelters would add `
            + `${addedShelters.map((g) => g.name).join(' + ')} for `
            + `${groupedMeals} meals across ${groupedCount} shelters.`
        : `${shelterName} alone, ${soloMeals} meals.`;
    const ok = await confirmAction(
      `Assign ${names} as ${roleLabel}?`,
      `Assign means confirmed now: ${names} `
      + `${selectedFamilies.length === 1 ? 'is' : 'are'} confirmed `
      + `as ${roleLabel.toLowerCase()} for ${shelterName} on `
      + `${formatDate(s.date)} and notified on WhatsApp.\n\n`
      + groupingLine
      + (overrideSelected
        ? '\n\nIncludes a family whose earlier invite declined '
          + 'or expired; you looked them up and selected them, so '
          + 'they will be assigned despite the earlier decline.'
        : '')
      + (replaced
        ? `\n\nThis replaces ${displayName(replaced.name, 'the assigned family')}, `
          + 'who will be messaged on WhatsApp that they are no '
          + 'longer assigned.'
        : ''),
      `Assign ${totalMeals} meals`);
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    let assigned = 0;
    try {
      for (const family of selectedFamilies) {
        await api.assignShift(shiftId, family.id, apiRole,
          groupingApplies && groupNearby);
        assigned += 1;
      }
      setSelected(new Set()); setLookup('');
      setNotice(assigned === 1
        ? `Assignment saved: ${names} confirmed as `
          + `${roleLabel.toLowerCase()}, ${totalMeals} meals`
          + (totalShelters > 1
            ? ` across ${totalShelters} shelters` : '')
          + '. The family is notified on WhatsApp.'
        : `${assigned} families assigned as contributors. `
          + 'They are notified on WhatsApp.');
      await reloadAll();
    } catch (e) {
      setError(errText(e, 'That did not go through.')
        + (assigned
          ? ` ${assigned} of ${selectedFamilies.length} assignments `
            + 'were saved before this error.'
          : ''));
      if (assigned) await reloadAll();
    } finally { setBusy(false); }
  };

  const remindAll = async () => {
    const ok = await confirmAction(
      `Remind ${pending.length} pending `
      + `${pending.length === 1 ? 'family' : 'families'}?`,
      'Each pending family gets a reminder to confirm host, '
      + 'contributor or delivery, pick another date, or skip. '
      + 'Families invited or reminded today are skipped.',
      'Send reminders');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.remindPendingInvites(shiftId);
      setNotice(`${result.reminded_count ?? 0} reminder(s) sent`
        + (result.reminder_skipped_count
          ? `; ${result.reminder_skipped_count} skipped `
            + '(invited or reminded today).' : '.'));
      await invites.reload();
    } catch (e) {
      setError(errText(e, 'Reminders were not sent.'));
    } finally { setBusy(false); }
  };

  const withdraw = async (row: (typeof rows)[number]) => {
    const ok = await confirmAction('Withdraw this invite?',
      `${displayName(row.family_name, 'This family')} will be told `
      + 'the invite is withdrawn.', 'Withdraw');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.withdrawOffer(row.id);
      setNotice('Invite withdrawn.');
      await reloadAll();
    } catch (e) {
      setError(errText(e, 'That did not go through.'));
    } finally { setBusy(false); }
  };

  const suggestionLine = (row: {
    never_served?: boolean; days_since_last_signup?: number | null;
    services_last_12m?: number; auto_scheduling_on?: boolean }) => (
    `${row.never_served ? 'never served'
      : `last served ${row.days_since_last_signup ?? '?'} days ago`}`
    + ` · ${row.services_last_12m ?? 0} in 12 mo`
    + (row.auto_scheduling_on ? ' · auto-scheduling on' : ''));

  const familyRow = (familyId: Id, name: string, detail: string,
    opts?: { nextUp?: boolean; disabled?: boolean }) => {
    const isSelected = selected.has(String(familyId));
    const label = `${displayName(name, 'A family')}`
      + `${opts?.nextUp ? ', next up' : ''}. ${detail}`;
    return (
      <Pressable key={String(familyId)}
        accessibilityRole="checkbox"
        accessibilityLabel={label}
        accessibilityState={{ checked: isSelected,
          disabled: Boolean(opts?.disabled) }}
        disabled={opts?.disabled}
        onPress={() => toggleSelected(String(familyId))}
        style={({ pressed }) => ({
          flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
          paddingVertical: spacing.sm, paddingHorizontal: spacing.sm,
          borderRadius: radius.md, borderWidth: 1,
          borderColor: isSelected ? colors.purple : colors.hairline,
          backgroundColor: isSelected
            ? colors.purpleTint : colors.surface,
          opacity: pressed ? 0.7 : opts?.disabled ? 0.55 : 1,
        })}>
        <View accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
          style={{
            width: '7%', aspectRatio: 1, maxWidth: 28, minWidth: 22,
            borderRadius: radius.sm, borderWidth: 1,
            borderColor: colors.purple, alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: isSelected
              ? colors.purple : colors.surface,
          }}>
          {isSelected ? (
            <Text style={{ color: colors.surface,
              fontFamily: fonts.bold }}>✓</Text>
          ) : null}
        </View>
        <FamilyAvatar name={displayName(name, 'A family')}
          avatarUrl={poolById.get(String(familyId))?.avatarUrl}
          size={36} />
        <View style={{ flex: 1, gap: 2 }}>
          <Text style={typography.bodyStrong}>
            {displayName(name, 'A family')}
            {opts?.nextUp ? ' · Next up' : ''}
          </Text>
          <Text style={typography.small}>{detail}</Text>
        </View>
      </Pressable>);
  };

  const showNextAuto = role === 'cook' || role === 'any';
  const nextAuto = showNextAuto
    ? (inviteData?.next_auto_candidates ?? []) : [];
  const nextAutoIds = new Set(nextAuto.map((r) => String(r.family_id)));
  const suggestions = (inviteData?.suggestions ?? [])
    .filter((r) => !nextAutoIds.has(String(r.family_id)));
  const shownSuggestions = showAllSuggestions
    ? suggestions.slice(0, 30) : suggestions.slice(0, 10);
  const q = lookup.trim().toLowerCase();
  const qDigits = q.replace(/\D/g, '');
  const lookupResults = q ? (pool.data ?? []).filter((f) =>
    f.name.toLowerCase().includes(q)
    || (f.memberNames ?? []).some((n) => n.toLowerCase().includes(q))
    || (f.mainShelterName ?? '').toLowerCase().includes(q)
    || (f.distinguish ?? '').toLowerCase().includes(q)
    || (qDigits.length >= 3 && (f.memberPhones ?? []).some(
      (p) => p.replace(/\D/g, '').includes(qDigits))))
    .slice(0, 10) : [];

  const statusChip = (label: string, familyName?: string | null,
    avatarUrl?: string | null, onPress?: () => void,
    hint?: string) => (
    <Pressable key={label} onPress={onPress} disabled={!onPress}
      accessibilityRole={onPress ? 'button' : 'text'}
      accessibilityLabel={hint ? `${label}. ${hint}` : label}
      style={({ pressed }) => ({
        flexDirection: 'row', alignItems: 'center', gap: spacing.xs,
        paddingVertical: spacing.xs, paddingHorizontal: spacing.sm,
        borderRadius: radius.pill,
        backgroundColor: familyName
          ? colors.successTint : colors.purpleTint,
        opacity: pressed ? 0.7 : 1,
      })}>
      {familyName ? (
        <FamilyAvatar name={familyName} avatarUrl={avatarUrl} size={24} />
      ) : null}
      <Text style={typography.bodyStrong}>{label}</Text>
    </Pressable>
  );

  const overflowItem = (title: string, onPress?: () => void,
    danger?: boolean) => (
    <Pressable key={title} onPress={onPress} disabled={!onPress}
      accessibilityRole={onPress ? 'button' : 'text'}
      accessibilityLabel={title}
      accessibilityState={{ disabled: !onPress }}
      style={({ pressed }) => ({
        paddingVertical: spacing.sm, paddingHorizontal: spacing.sm,
        borderRadius: radius.md,
        backgroundColor: colors.surface,
        opacity: pressed ? 0.7 : onPress ? 1 : 0.55,
      })}>
      <Text style={[typography.body,
        danger ? { color: colors.danger } : null]}>{title}</Text>
    </Pressable>
  );

  return (
    <Screen footer={future ? (
      <View style={{ gap: spacing.xs }}>
        <View style={{ flexDirection: 'row', gap: spacing.sm }}>
          <View style={{ flex: 1 }}>
            <Button
              title={selected.size ? `Invite ${selected.size}` : 'Invite'}
              disabled={!selected.size || busy} loading={busy}
              onPress={() => void sendInvites()} />
          </View>
          <View style={{ flex: 1 }}>
            <Button title="Assign" variant="secondary"
              disabled={!canAssign}
              onPress={() => void assignSelected()} />
          </View>
        </View>
        <Text style={typography.small}>
          {selected.size && assignHint
            ? assignHint
            : 'Invite: family confirms. Assign: confirmed now, '
              + 'family notified.'}
        </Text>
      </View>
    ) : undefined}>
      <View style={{ flexDirection: 'row', alignItems: 'flex-start',
        gap: spacing.sm }}>
        <View style={{ flex: 1, gap: 2 }}>
          <Text style={typography.title}>{shelterName}</Text>
          <Text style={typography.body}>
            {formatDate(s.date)}
            {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
            {soloMeals ? ` · ${soloMeals} meals` : ''}
          </Text>
        </View>
        <Button title={moreOpen ? 'Close' : 'More options'}
          variant="ghost"
          onPress={() => setMoreOpen(!moreOpen)} />
      </View>
      {moreOpen ? (
        <Card>
          {s.cook_family && future ? overflowItem(
            s.menu_names?.length
              ? `Menu: ${s.menu_names.join(', ')} — change`
              : 'Choose menu',
            () => navigation.navigate('MenuPartyCard', { shiftId }))
            : overflowItem(s.menu_names?.length
              ? `Menu: ${s.menu_names.join(', ')}`
              : 'Menu: assign a host first, then choose together')}
          {s.party_id ? overflowItem(
            'View cook-together Signup / invite card',
            () => navigation.navigate('PartyDetail',
              { partyId: s.party_id! })) : null}
          {future && s.cook_family && s.delivery_family
            ? overflowItem('Unassign host + delivery', () => void act(
              () => api.unassignShift(shiftId, 'cook_delivery'),
              'Host and delivery jobs freed.',
              ['Unassign host + delivery?',
                sameFamilyBothJobs
                  ? `${displayName(s.cook_family!.name, 'The host family')} will no longer cook or deliver this Signup. Both jobs are freed together, and this Signup needs a family again.`
                  : `${displayName(s.cook_family!.name, 'The host family')} will no longer cook and ${displayName(s.delivery_family!.name, 'the delivery family')} will no longer deliver this Signup. Both jobs are freed together, and this Signup needs a family again.`,
                'Unassign both'])) : null}
          {sharedLinkId !== undefined
            ? overflowItem('Turn off shared link', turnOffSharedLink)
            : null}
          {(s.open_replacements ?? 0) > 0 ? overflowItem(
            `${s.open_replacements} open `
            + `${s.open_replacements === 1 ? 'substitute' : 'substitutes'}`)
            : null}
          {overflowItem(exceptionsOpen
            ? 'Hide exceptions' : 'Exceptions (cancel / no-show / closure)',
          () => setExceptionsOpen(!exceptionsOpen))}
          {overflowItem('Delete Signup', () => void (async () => {
            setError(undefined);
            try {
              if (await deleteShiftWithGuard(shiftId)) {
                navigation.goBack();
              }
            } catch (e) {
              setError(errText(e, 'Could not delete that Signup.'));
            }
          })(), true)}
        </Card>
      ) : null}
      {exceptionsOpen ? (
        <SignupExceptionsCard shiftId={shiftId} date={String(s.date)}
          stage={s.lifecycle_stage} hasCook={Boolean(s.cook_family)}
          busy={busy}
          onDone={reloadAll} />
      ) : null}

      <View style={{ flexDirection: 'row', flexWrap: 'wrap',
        gap: spacing.sm }}>
        {statusChip(
          `Host · ${s.cook_family
            ? displayName(s.cook_family.name, 'family assigned')
            : 'Open'}`,
          s.cook_family ? displayName(s.cook_family.name) : null,
          s.cook_family?.avatar_url,
          future && s.cook_family ? () => unassign('cook') : undefined,
          future && s.cook_family ? 'Tap to unassign host' : undefined)}
        {statusChip(
          `Delivery · ${s.delivery_family
            ? displayName(s.delivery_family.name, 'family assigned')
            : 'Open'}`,
          s.delivery_family
            ? displayName(s.delivery_family.name) : null,
          s.delivery_family?.avatar_url,
          future && s.delivery_family
            ? () => unassign('delivery') : undefined,
          future && s.delivery_family
            ? 'Tap to unassign delivery' : undefined)}
        {statusChip(`Contributors ${contributorCount} of 8`,
          contributorCount ? contributorNames[0] : null,
          (s.contributors ?? []).find(
            (c) => c.role === 'contributor')?.avatar_url,
          contributorNames.length
            ? () => setContributorsOpen(!contributorsOpen)
            : undefined,
          contributorNames.length
            ? 'Tap to see contributor families' : undefined)}
      </View>
      {contributorsOpen && contributorNames.length ? (
        <Text style={typography.small}>
          Contributors: {contributorNames.join(', ')}
        </Text>
      ) : null}
      {alreadyGrouped ? (
        <Pressable onPress={() => setGroupOpen(!groupOpen)}
          accessibilityRole="button"
          accessibilityLabel={`Grouped Signup, ${totalMeals} meals `
            + `total, ${totalShelters} shelters. Tap for breakdown.`}
          accessibilityState={{ expanded: groupOpen }}
          style={{ paddingVertical: spacing.xs }}>
          <Text style={typography.small}>
            {`Grouped: ${totalMeals} meals total · `
              + `${totalShelters} shelters ${groupOpen ? '⌄' : '›'}`}
          </Text>
          {groupOpen ? (
            <Text style={typography.small}>
              {`${shelterName} (${soloMeals} meals)`
                + (s.linked_shifts ?? [])
                  .map((g) => ` + ${g.name} (${g.meals_needed} meals)`)
                  .join('')
                + '. One cooking, one delivery pickup. Unassigning '
                + 'the host here detaches this shelter; the linked '
                + 'shelters keep their host.'}
            </Text>
          ) : null}
        </Pressable>
      ) : null}

      {invites.loading && !inviteData ? <Loading />
        : invites.error && !inviteData ? (
          <ErrorState message={invites.error} onRetry={invites.reload} />
        ) : pending.length || declined.length ? (
          <View style={{ gap: spacing.sm }}>
            <Pressable onPress={() => setPendingOpen(!pendingOpen)}
              accessibilityRole="button"
              accessibilityLabel={[
                pending.length ? `${pending.length} pending` : '',
                declined.length
                  ? `${declined.length} declined/expired` : '',
              ].filter(Boolean).join(', ')
                + '. Tap to see families.'}
              accessibilityState={{ expanded: pendingOpen }}
              style={{ paddingVertical: spacing.xs }}>
              <Text style={typography.body}>
                {[
                  pending.length ? `${pending.length} pending` : '',
                  declined.length
                    ? `${declined.length} declined/expired` : '',
                ].filter(Boolean).join(' · ')}
                {pendingOpen ? ' ⌄' : ' ›'}
              </Text>
            </Pressable>
            {pendingOpen ? (<>
              {[...pending, ...declined].map((row) => (
                <View key={String(row.id)}
                  style={{ flexDirection: 'row',
                    alignItems: 'center', gap: spacing.sm,
                    paddingLeft: spacing.sm }}>
                  <FamilyAvatar
                    name={displayName(row.family_name, 'A family')}
                    avatarUrl={poolById.get(String(row.family_id))
                      ?.avatarUrl}
                    size={32} />
                  <View style={{ flex: 1, gap: 2 }}>
                    <Text style={typography.body}>
                      {displayName(row.family_name, 'A family')}
                      {' · '}{inviteStatusLabel(row)}
                      {' · '}{inviteRoleLabel(
                        row.invited_role ?? row.role)}
                      {' · '}{inviteSourceLabel(row.source)}
                    </Text>
                    {row.status === 'pending' && row.expires_at ? (
                      <Text style={typography.small}>
                        Expires {formatDate(row.expires_at.slice(0, 10))}
                        {row.reminders_sent
                          ? ` · ${row.reminders_sent} reminder(s) sent`
                          : ''}
                      </Text>
                    ) : null}
                    {row.status === 'pending' && future ? (
                      <TextLink title="Withdraw invite"
                        disabled={busy}
                        onPress={() => void withdraw(row)} />
                    ) : null}
                  </View>
                </View>))}
              {future && pending.length ? (
                <Button
                  title={`Remind all pending (${pending.length})`}
                  variant="secondary" disabled={busy} loading={busy}
                  onPress={() => void remindAll()} />
              ) : null}
            </>) : null}
          </View>
        ) : null}

      {pendingAsks.length ? (
        <View style={{ gap: spacing.sm }}>
          <Pressable onPress={() => setAsksOpen(!asksOpen)}
            accessibilityRole="button"
            accessibilityLabel={`${pendingAsks.length} `
              + `${pendingAsks.length === 1 ? 'family' : 'families'} `
              + 'asking to serve. Tap to review.'}
            accessibilityState={{ expanded: asksOpen }}
            style={{ paddingVertical: spacing.xs }}>
            <Text style={typography.body}>
              {`${pendingAsks.length} `
                + `${pendingAsks.length === 1 ? 'family' : 'families'} `
                + `asking to serve ${asksOpen ? '⌄' : '›'}`}
            </Text>
          </Pressable>
          {asksOpen ? pendingAsks.map((a) => (
            <ApplicationCard key={String(a.id)} application={a}
              fairnessLabel={poolById.get(String(a.family?.id))
                ?.fairnessLabel}
              onDone={reloadAll} />)) : null}
        </View>
      ) : null}

      {!future ? (
        <Card><Text style={typography.body}>
          This Signup has passed, so families can no longer be
          invited or assigned. Waiting-for-pics and ready-for-post
          steps still work from Signups / Thank-you posts.
        </Text></Card>
      ) : (<>
        <Button title="Share invitation link" variant="secondary"
          disabled={sharing} loading={sharing}
          onPress={() => void shareLink()} />

        <View style={{ gap: spacing.sm }}>
          <Text style={typography.sectionLabel}>Role</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap',
            gap: spacing.sm }}>
            {([['cook', 'Host'], ['delivery', 'Delivery'],
              ['contributor', 'Contributor'],
              ['any', 'Any']] as [InviteRoleKey, string][])
              .map(([key, label]) => (
                <Chip key={key} label={label} selected={role === key}
                  onPress={() => {
                    setRole(key); setRoleTouched(true);
                  }} />))}
          </View>
        </View>

        {groupingApplies ? (
          <View style={{ gap: spacing.xs }}>
            <ToggleRow
              label={`Include nearby shelters — ${groupedMeals} `
                + `meals total · ${groupedCount} shelters`}
              value={groupNearby} onChange={setGroupNearby}
              description={groupNearby
                ? 'One cooking, one delivery pickup.'
                : `${shelterName} alone, ${soloMeals} meals.`} />
            <Pressable onPress={() => setGroupOpen(!groupOpen)}
              accessibilityRole="button"
              accessibilityLabel="Nearby shelters breakdown"
              accessibilityState={{ expanded: groupOpen }}
              style={{ paddingVertical: spacing.xs }}>
              <Text style={typography.small}>
                {groupOpen ? 'Hide breakdown ⌄' : 'See breakdown ›'}
              </Text>
            </Pressable>
            {groupOpen ? (
              <Text style={typography.small}>
                {`${shelterName} (${soloMeals} meals)`
                  + addedShelters
                    .map((g) => ` + ${previewLine(g)}`).join('')
                  + ` = ${groupedMeals} meals across `
                  + `${groupedCount} shelters.`}
              </Text>
            ) : null}
          </View>
        ) : null}

        <View style={{ gap: spacing.sm }}>
          <View style={{ flexDirection: 'row',
            justifyContent: 'space-between', alignItems: 'center' }}>
            <Text style={typography.heading}>Select families</Text>
            {nextAuto.length ? (
              <Text style={typography.small}>Next up first</Text>
            ) : null}
          </View>
          {invites.loading && !inviteData ? <Loading />
            : invites.error && !inviteData ? (
              <ErrorState message={invites.error}
                onRetry={invites.reload} />
            ) : (<>
              {nextAuto.map((row) => familyRow(
                row.family_id, row.family_name,
                suggestionLine(row), { nextUp: true }))}
              {shownSuggestions.map((row) => familyRow(
                row.family_id, row.family_name,
                suggestionLine(row)))}
              {nextAuto.length === 0 && suggestions.length === 0 ? (
                <Text style={typography.body}>
                  No eligible families to suggest. Look a family up
                  below.
                </Text>
              ) : null}
              {suggestions.length > 10 ? (
                <Button title={showAllSuggestions ? 'Show fewer'
                  : `Show more suggestions (${Math.min(suggestions.length, 30) - 10} more)`}
                  variant="secondary"
                  onPress={() => setShowAllSuggestions(
                    !showAllSuggestions)} />
              ) : null}
            </>)}
          <TextField label="Search families"
            value={lookup} onChangeText={setLookup}
            placeholder="Family, member, phone, main shelter"
            autoCapitalize="none" />
          {q && pool.loading && !pool.data ? <Loading />
            : q && pool.error && !pool.data ? (
              <ErrorState message={pool.error} onRetry={pool.reload} />
            ) : q && lookupResults.length === 0 ? (
              <Text style={typography.small}>
                No matching family found.
              </Text>
            ) : lookupResults.map((f) => familyRow(
              f.id, f.name,
              f.placeholder
                ? 'Name not added yet — add their name in Volunteers '
                  + 'before inviting or assigning'
                  + (f.distinguish ? ` · ${f.distinguish}` : '')
                : `${f.fairnessLabel}`
                  + (terminalIds.has(String(f.id))
                    ? ' · declined/expired earlier — selecting means '
                      + 'invite or assign despite the decline'
                    : pendingIds.has(String(f.id))
                      ? ' · already invited, pending'
                      : acceptedIds.has(String(f.id))
                        ? ' · already on the team' : '')
                  + (f.autoOn ? ' · auto-scheduling on' : '')
                  + (f.detail ? ` · ${f.detail}` : '')
                  + (f.distinguish ? ` · ${f.distinguish}` : ''),
              { disabled: f.placeholder }))}
          {selected.size ? (
            <Text style={typography.small}>
              {`Selected: ${selectedFamilies
                .map((f) => displayName(f.name)).join(', ')}`}
            </Text>
          ) : null}
        </View>
      </>)}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Screen>
  );
}

/** Host cancel / no-show / shelter closure for one Signup. */
function SignupExceptionsCard({ shiftId, date, stage, hasCook, busy,
  onDone }: {
  shiftId: Id; date: string; stage?: string; hasCook: boolean;
  busy: boolean; onDone: () => Promise<void>;
}) {
  const [note, setNote] = useState('');
  const [acting, setActing] = useState<SignupExceptionKind | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const past = date < localTodayISO();
  const pastOrToday = date <= localTodayISO();
  if (stage === 'completed' || stage === 'ready_for_post'
    || stage === 'cancelled') {
    return (
      <Card>
        <Text style={typography.heading}>Exceptions</Text>
        <Text style={typography.body}>
          {stage === 'cancelled'
            ? 'This Signup is cancelled.'
            : 'This Signup is already ready/completed, so host '
              + 'cancel, no-show and closure no longer apply.'}
        </Text>
      </Card>
    );
  }
  const run = async (kind: SignupExceptionKind, title: string,
    message: string, confirmLabel: string, done: string) => {
    const ok = await confirmAction(title, message, confirmLabel);
    if (!ok) return;
    setActing(kind); setError(undefined); setNotice(undefined);
    try {
      await api.shiftException(shiftId, kind, note);
      setNotice(done);
      await onDone();
    } catch (e) {
      setError(errText(e, 'That did not go through.'));
    } finally { setActing(undefined); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Exceptions</Text>
      <TextField label="Note (optional, kept on this Signup)"
        value={note} onChangeText={setNote}
        placeholder="e.g. Family emergency / shelter renovation" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {!past && hasCook ? (
        <Button title="Host family cancelled" variant="secondary"
          loading={acting === 'host_cancel'} disabled={busy}
          onPress={() => void run('host_cancel',
            'Host family cancelled?',
            'The cook job frees up and this Signup goes back to '
            + 'Needs a family, so asks and alternates can fill it. '
            + 'The family is notified.',
            'Record cancel',
            'Recorded. This Signup needs a family again.')} />
      ) : null}
      {pastOrToday && hasCook ? (
        <Button title="Host family did not show" variant="secondary"
          loading={acting === 'no_show'} disabled={busy}
          onPress={() => void run('no_show',
            'Record a no-show?',
            'This Signup is cancelled with no service credit. '
            + 'Follow up with the family directly.',
            'Record no-show',
            'No-show recorded. No service credit was given.')} />
      ) : null}
      <Button title="Shelter closed that Signup" variant="danger"
        loading={acting === 'shelter_closure'} disabled={busy}
        onPress={() => void run('shelter_closure',
          'Shelter closed that Signup?',
          'This Signup is cancelled and assigned families are '
          + 'notified. For a longer closure, use Manage shelter '
          + 'Closure.',
          'Cancel Signup',
          'Signup cancelled and families notified.')} />
    </Card>
  );
}

function RecognitionCard({ post, onDone }: {
  post: Recognition; onDone: () => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(post.title ?? '');
  const [body, setBody] = useState(post.body ?? '');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const id = post.id!;

  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await onDone(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  return (
    <Card>
      <Text style={typography.body}>{post.title ?? displayName(post.family_name, 'Thank-you post')}</Text>
      <Text style={typography.small}>
        {[post.shelter_name, post.family_name ? displayName(post.family_name, 'host family') : null,
          post.award_tier ? statusLabel(post.award_tier) : null]
          .filter(Boolean).join(' · ')}
      </Text>
      {post.status ? <Chip label={statusLabel(post.status)} selected={post.status === 'approved'} /> : null}
      {post.body ? <Text style={typography.body}>{post.body}</Text> : null}
      {post.rejection_reason
        ? <Text style={typography.small}>Rejected: {post.rejection_reason}</Text> : null}
      {editing ? (
        <>
          <TextField required label="Title" value={title} onChangeText={setTitle} />
          <TextField required label="Post text" value={body} onChangeText={setBody} multiline />
          <Button title="Save" loading={busy} onPress={() => void act(async () => {
            await api.updateRecognition(id, { title, body });
            setEditing(false);
            return 'Post updated (a rejected post returns to draft).';
          })} />
        </>
      ) : (
        <Button title="Edit post" variant="ghost" disabled={busy}
          onPress={() => setEditing(true)} />
      )}
      {!editing && (post.status === 'draft' || post.status === 'rejected') ? (
        <Button title="Approve" loading={busy} onPress={() => void act(async () => {
          await api.approveRecognition(id);
          return 'Approved. It can now be published from the Approved section.';
        })} />
      ) : null}
      {!editing && post.status === 'approved' ? (
        <Button title="Publish approved post" loading={busy}
          onPress={() => void act(async () => {
            const ok = await confirmAction('Publish this thank-you post?',
              'If Facebook/Instagram is connected and live, this posts publicly. In preview mode nothing is posted.',
              'Publish');
            if (!ok) return 'Not published.';
            const result = await api.publishRecognition(id);
            const summary = result.results
              .map((r) => `${r.channel}: ${r.status}${r.error ? ` (${r.error})` : ''}`)
              .join(' · ');
            return `Publish result — ${summary || result.post.status || 'done'}. `
              + 'Preview mode accounts log only and post nothing.';
          })} />
      ) : null}
      {!editing && post.status !== 'published' && post.status !== 'rejected' ? (
        <>
          <TextField label="Rejection reason (optional)" value={reason}
            onChangeText={setReason} />
          <Button title="Reject" variant="danger" disabled={busy}
            onPress={() => void act(async () => {
              await api.rejectRecognition(id, reason.trim() || undefined);
              return 'Rejected. Edit it to return it to draft.';
            })} />
        </>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Card>
  );
}

/** O4 chase card: exactly what is missing + nudge the host family. */
function WaitingForPicsCard({ item, onDone }: {
  item: HomeLifecycleItem; onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [forceNext, setForceNext] = useState(false);
  const [reason, setReason] = useState('');
  const [familyName, setFamilyName] = useState(
    item.needs_family_name ? '' : (item.family_name ?? ''));
  const checklist = item.checklist ?? [];
  const missing = checklist.filter((c) => !c.done);
  const nudge = async () => {
    const missingLabels = checklist.filter((c) => !c.done)
      .map((c) => c.label.toLowerCase()).join(', ');
    const ok = await confirmAction(
      'Nudge the host family?',
      `They will be messaged what is still missing: ${missingLabels}.`
      + (forceNext
        ? ' They were nudged recently; send again anyway?' : ''),
      'Send nudge');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.nudgeWaitingForPics(item.shift_id, forceNext);
      setForceNext(false);
      if (result.notification.status === 'blocked') {
        setError(`Message not sent: ${result.notification.blocked_reason ?? 'WhatsApp messages are off for this family'}. Contact them directly, or upload pics for them below.`);
      } else setNotice(result.detail);
      await onDone();
    } catch (e) {
      const message = errText(e, 'Could not send the nudge.');
      if (/already nudged/i.test(message)) setForceNext(true);
      setError(message);
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>
        {waitingStageLabel(item.consented_photo_count)} ·{' '}
        {item.shelter_name} · {formatDate(item.date)}
      </Text>
      <Text style={typography.small}>
        Host: {displayName(item.family_name, 'host family')} ·{' '}
        {picsSharedLine(item.consented_photo_count) ?? 'no pics yet'}
        {item.last_nudged_at
          ? ` · last nudged ${formatDate(item.last_nudged_at.slice(0, 10))}`
          : ' · not nudged yet'}
      </Text>
      {checklist.map((c) => (
        <Text key={c.key} style={typography.body}>
          {c.done ? '✓' : '○'} {c.label}
          {c.done ? ` — ${c.detail}` : ` — missing (${c.detail})`}
        </Text>
      ))}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {missing.length ? (
        <Text style={typography.small}>
          Still needed: {missing.map((c) => c.detail
            ? `${c.label} (${c.detail})` : c.label).join('; ')}.
        </Text>
      ) : null}
      <Button title="Upload pics for them" variant="secondary"
        onPress={() => navigation.navigate('SignupDetail',
          { shiftId: item.shift_id, section: 'photos' })} />
      <Button title={forceNext ? 'Message host again anyway' : 'Message host'}
        loading={busy} onPress={() => void nudge()} />
      {item.needs_family_name ? (
        <TextField required label="Host family name" value={familyName}
          onChangeText={setFamilyName} placeholder="e.g. Sharma family" />
      ) : null}
      <TextField required label="No pics? Reason (required to mark ready without pics)"
        value={reason} onChangeText={setReason}
        placeholder="e.g. Host has no photos, confirmed by phone" />
      <Button title="Mark ready without pics" variant="ghost"
        disabled={busy || !reason.trim()
          || (item.needs_family_name && !familyName.trim())}
        onPress={() => void (async () => {
          const ok = await confirmAction(
            'Mark ready without pics?',
            `Reason recorded: ${reason.trim()}. This Signup moves to Ready to post with no photos.`,
            'Mark ready');
          if (!ok) return;
          setBusy(true); setError(undefined); setNotice(undefined);
          try {
            await api.markReadyWithoutPics(
              item.shift_id, reason.trim(), familyName.trim() || undefined);
            setNotice('Marked ready without pics.');
            await onDone();
          } catch (e) {
            setError(errText(e, 'Could not mark ready.'));
          } finally { setBusy(false); }
        })()} />
      <Button title="View Signup" variant="ghost"
        onPress={() => navigation.navigate('SignupDetail',
          { shiftId: item.shift_id })} />
    </Card>
  );
}

type QueueTab = 'ready' | 'waiting' | 'approve';

/**
 * Thank-you queue in three tabs: Ready (post it), Needs
 * pics/details (nudge host) and Approve (thank-you drafts, with
 * posts in a secondary section below them, ready to publish).
 * Opens on the first tab that has work, so an empty Ready tab
 * never hides waiting or approve work behind it.
 */
export function RecognitionQueueScreen(
  { route }: { route: { params?: { shelterId?: Id; shelterName?: string;
    tab?: QueueTab; shiftId?: Id } } },
) {
  const navigation = useNav();
  const shelterId = route.params?.shelterId;
  // Null until the organizer picks a tab: until then the screen
  // opens on the first tab with work (Ready, then Waiting, then
  // Approve). Once picked, their tab stays put across reloads.
  const [chosenTab, setChosenTab] = useState<QueueTab | null>(
    route.params?.tab ?? null);
  // Deep links name the exact tab; follow them even when this
  // screen is already mounted under another tab.
  useEffect(() => {
    if (route.params?.tab) setChosenTab(route.params.tab);
  }, [route.params?.tab]);
  const queue = useAsync(
    () => api.recognitionQueue({ shelter: shelterId }),
    [shelterId], { pollMs: LIST_POLL_MS });
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  // The queue runs on GET shifts/queue/ (counts + items, ready
  // first, no date window), not home-summary's windowed lifecycle
  // items, so old waiting Signups cannot fall out of view.
  const home = useAsync(
    () => api.shiftQueue(slug, shelterId),
    [slug, shelterId], { pollMs: LIST_POLL_MS });
  const toItem = (i: ShiftQueueItem): HomeLifecycleItem => ({
    shift_id: String(i.id), date: String(i.date ?? ''),
    shelter_name: i.shelter?.name ?? i.shelter_name ?? 'Shelter',
    shelter_id: String(i.shelter?.id ?? ''),
    family_name: i.family_name ?? i.cook_family?.name ?? null,
    needs_family_name: i.needs_family_name,
    stage: i.queue_stage, checklist: i.checklist, missing: i.missing,
    last_nudged_at: i.last_nudged_at,
    host_attendees: i.host_attendees, host_meal: i.host_meal,
    host_meals_count: i.host_meals_count,
    photo_count: i.photo_count ?? 0,
    consented_photo_count: i.consented_photo_count ?? 0,
    caption: i.caption ?? i.post_caption ?? null,
    photos: i.photos ?? [],
  });
  // Thank-you queue is past work only: a future Signup never
  // appears here, whatever stage its stored data carries.
  const queueItems = (home.data?.items ?? []).map(toItem)
    .filter((i) => i.date <= localTodayISO())
    // Exact Signup deep link: show only that Signup's card.
    .filter((i) => !route.params?.shiftId
      || String(i.shift_id) === String(route.params.shiftId));
  const readyItems = queueItems.filter((i) => i.stage === 'ready_for_post');
  const waitingItems = queueItems.filter(
    (i) => i.stage === 'waiting_for_pics');
  const [readyBusy, setReadyBusy] = useState<string | undefined>();
  const [readyNotice, setReadyNotice] = useState<string | undefined>();
  const [readyNames, setReadyNames] = useState<Record<string, string>>({});
  const [readyError, setReadyError] = useState<string | undefined>();
  const [captions, setCaptions] = useState<Record<string, string>>({});
  const [zoomPhoto, setZoomPhoto] = useState<string | undefined>();
  // Prefill the host name from the queue item when it is a real
  // name; only placeholder names need typing.
  React.useEffect(() => {
    setReadyNames((current) => {
      const next = { ...current };
      for (const item of readyItems) {
        if (next[item.shift_id] === undefined && item.family_name
          && !item.needs_family_name) {
          next[item.shift_id] = item.family_name;
        }
      }
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readyItems.map((i) => i.shift_id).join('|')]);

  const posts = queue.data ?? [];
  const draftPosts = posts.filter(
    (post) => post.status === 'draft' || post.status === 'rejected');
  const approvedPosts = posts.filter((post) => post.status === 'approved');
  const otherPosts = posts.filter(
    (post) => !['draft', 'rejected', 'approved'].includes(post.status ?? ''));
  const counts = {
    ready: readyItems.length,
    waiting: waitingItems.length,
    approve: draftPosts.length,
    approved: approvedPosts.length,
    other: otherPosts.length,
  };
  // Approved/other posts live in the Approve tab too, so that tab
  // counts as having work even with no drafts left to approve.
  const tabHasWork: Record<QueueTab, boolean> = {
    ready: counts.ready > 0,
    waiting: counts.waiting > 0,
    approve: counts.approve + counts.approved + counts.other > 0,
  };
  const firstTabWithWork = (['ready', 'waiting', 'approve'] as QueueTab[])
    .find((tab) => tabHasWork[tab]);
  const tab = chosenTab ?? firstTabWithWork ?? 'ready';
  const tabCount = tab === 'ready' ? counts.ready
    : tab === 'waiting' ? counts.waiting
    : counts.approve + counts.approved + counts.other;
  const elsewhere = (['ready', 'waiting', 'approve'] as QueueTab[])
    .filter((other) => other !== tab && tabHasWork[other]);
  const loading = queue.loading || home.loading;
  const error = queue.error ?? home.error;

  const readyCard = (item: HomeLifecycleItem) => (
    <Card key={item.shift_id}>
      <Text style={typography.heading}>
        Ready · {item.shelter_name} · {formatDate(item.date)}
      </Text>
      <Text style={typography.small}>
        Host: {displayName(item.family_name, 'host family')} ·{' '}
        {picsSharedLine(item.consented_photo_count)
          ?? `${item.photo_count} pic${item.photo_count === 1 ? '' : 's'}`}
      </Text>
      <Text style={typography.small}>
        {item.photos.length} photo{item.photos.length === 1 ? '' : 's'}.
        Tap a photo to see it bigger.
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {item.photos.map((uri) => (
          <Pressable key={uri} onPress={() => setZoomPhoto(uri)}>
            <Image source={{ uri }}
              style={{ width: 96, height: 96, borderRadius: 12 }}
              accessibilityLabel="Service photo, tap to zoom" />
          </Pressable>
        ))}
      </View>
      {item.needs_family_name ? (<>
        <Notice message="Host family name is still a placeholder. Add the real name before posting." tone="error" />
        <TextField required label="Host family name"
          value={readyNames[item.shift_id] ?? ''}
          onChangeText={(v) => {
            setReadyNames((m) => ({ ...m, [item.shift_id]: v }));
            if (v.trim()) {
              void api.sundayPost(item.shift_id, v.trim())
                .then((r) => setCaptions(
                  (m) => ({ ...m, [item.shift_id]: r.caption })))
                .catch(() => undefined);
            }
          }}
          placeholder="e.g. Sharma family" />
      </>) : null}
      <Text selectable style={typography.body}>
        {captions[item.shift_id] ?? item.caption ?? ''}
      </Text>
      <TextLink title="Copy / share caption first"
        onPress={() => void Share.share({
          message: captions[item.shift_id] ?? item.caption ?? '' })} />
      {item.needs_family_name && !(readyNames[item.shift_id] ?? '').trim()
        ? <Text style={typography.small}>
            Add the real host family name above before marking posted.
          </Text> : null}
      <Button title="Posted — mark completed"
        loading={readyBusy === item.shift_id}
        disabled={item.needs_family_name
          && !(readyNames[item.shift_id] ?? '').trim()}
        onPress={() => void (async () => {
          const ok = await confirmAction(
            'Mark this Signup as posted?',
            'Only do this after the thank-you post is actually posted. It moves to completed.',
            'Yes, posted');
          if (!ok) return;
          setReadyBusy(item.shift_id);
          setReadyError(undefined); setReadyNotice(undefined);
          try {
            await api.confirmSignupPosted(item.shift_id, readyNames[item.shift_id]);
            setReadyNotice('Marked completed. Thank you!');
            await home.reload();
          } catch (e) {
            setReadyError(errText(e, 'Could not mark posted.'));
          } finally { setReadyBusy(undefined); }
        })()} />
    </Card>
  );

  const postSection = (label: string, rows: Recognition[]) => (
    rows.length ? (
      <View key={label} style={{ gap: 12 }}>
        <Text style={typography.heading}>{label} ({rows.length})</Text>
        {rows.map((post) => (
          <RecognitionCard key={String(post.id)} post={post}
            onDone={queue.reload} />))}
      </View>
    ) : null
  );

  return (
    <Screen onRefresh={() => {
        void queue.reload(); void home.reload();
      }}
      refreshing={queue.refreshing || home.refreshing}>
      <Text style={typography.title}>Thank-you posts</Text>
      <Text style={typography.body}>
        {route.params?.shelterName ? `${route.params.shelterName} · ` : ''}
        Post ready Signups, nudge hosts who need pics or details, approve
        thank-you posts.
      </Text>
      <FilterRow value={tab} onChange={setChosenTab} options={[
        ['ready', `Ready (${counts.ready})`],
        ['waiting', `Needs pics/details (${counts.waiting})`],
        ['approve', `Approve (${counts.approve + counts.approved + counts.other})`],
      ]} />
      {readyNotice ? <Notice message={readyNotice} tone="success" /> : null}
      {readyError ? <Notice message={readyError} tone="error" /> : null}
      <Modal visible={Boolean(zoomPhoto)} transparent
        onRequestClose={() => setZoomPhoto(undefined)}>
        <Pressable accessibilityRole="button"
          accessibilityLabel="Close enlarged photo"
          accessibilityViewIsModal
          style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.9)',
          alignItems: 'center', justifyContent: 'center', padding: 16 }}
          onPress={() => setZoomPhoto(undefined)}>
          {zoomPhoto ? (
            <Image source={{ uri: zoomPhoto }}
              style={{ width: '100%', height: '80%' }}
              resizeMode="contain" accessibilityLabel="Service photo enlarged" />
          ) : null}
          <Text style={{ color: '#fff', marginTop: 12 }}>
            Tap anywhere to close
          </Text>
        </Pressable>
      </Modal>
      {loading ? <Loading />
        : error ? <ErrorState message={error}
            onRetry={() => { void queue.reload(); void home.reload(); }} />
        : tabCount === 0
          ? <EmptyState
              title={tab === 'ready' ? 'Nothing ready to post'
                : tab === 'waiting' ? 'Nobody needs pics or details'
                : 'No thank-you posts to approve'}
              message={elsewhere.length
                ? `${counts.ready} ready · ${counts.waiting} need pics/details · ${counts.approve} to approve — switch tabs above.`
                : 'Nothing ready, needing pics/details, or to approve here. Next: check Signups that need a family.'}
              actionTitle={elsewhere.length
                ? elsewhere[0] === 'ready' ? 'See ready to post'
                  : elsewhere[0] === 'waiting' ? 'See needs pics/details'
                  : 'See posts to approve'
                : 'See Signups that need action'}
              onAction={() => (elsewhere.length
                ? setChosenTab(elsewhere[0])
                : navigation.navigate('Tabs',
                  { screen: 'Shifts', params: { filter: 'needs' } }))} />
          : tab === 'ready'
            ? readyItems.map((item) => readyCard(item))
            : tab === 'waiting'
              ? waitingItems.map((item) => (
                <WaitingForPicsCard key={item.shift_id} item={item}
                  onDone={async () => { await home.reload(); }} />))
              : (<>
                  {postSection('To approve', draftPosts)}
                  {postSection('Approved — ready to publish', approvedPosts)}
                  {postSection('Other posts', otherPosts)}
                </>)}
    </Screen>
  );
}
