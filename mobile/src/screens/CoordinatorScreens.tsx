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
import { InviteLinksCard } from './InviteLinkScreens';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { statusLabel } from '../utils/labels';
import { picsSharedLine, waitingStageLabel } from '../utils/picsLabel';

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
      setNotice(`Signup added for ${formatDate(shift.date)}. It inherits the shelter menu. Find it in Signups.`);
      setDate(''); setMeals('');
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
  cook_delivery: 'Host + delivery',
}[role ?? ''] ?? role ?? '');

/** Organizer invite dashboard for one Signup (Phase 2): every
 * invited family with status, plus stale-first multi-select
 * invite. Families who declined/skipped/expired for this Signup
 * are never suggested again. Inviting beyond 3 pending warns. */
function InviteFamiliesCard({ shiftId, future }: {
  shiftId: Id; future: boolean;
}) {
  const invites = useAsync(() => api.shiftInvites(shiftId), [shiftId]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const data = invites.data;
  const toggle = (familyId: Id) => setSelected((prev) => {
    const next = new Set(prev);
    const key = String(familyId);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const send = async () => {
    if (!selected.size) return;
    const over = (data?.pending_count ?? 0) + selected.size
      > (data?.pending_target ?? 3);
    const ok = await confirmAction(
      `Invite ${selected.size} ${selected.size === 1 ? 'family' : 'families'}?`,
      'Each family gets a WhatsApp invite (or an in-app invite '
      + 'if WhatsApp is off for them) to pick host, contributor '
      + 'or delivery, another date, or skip. Invites expire in '
      + '3 days with reminders on day 1 and day 2.'
      + (over
        ? `\n\nThis takes pending invites past `
          + `${data?.pending_target ?? 3} for this Signup.`
        : ''),
      'Send invites');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.inviteFamilies(
        shiftId, [...selected]);
      setSelected(new Set());
      setNotice(
        `${result.created_count ?? 0} invite(s) sent.`
        + (result.warning ? ` ${result.warning}` : '')
        + (result.skipped?.length
          ? ` Skipped ${result.skipped.length} (already invited, `
            + 'declined before, blocked, or serving that date).'
          : ''));
      await invites.reload();
    } catch (e) {
      setError(errText(e, 'Invites were not sent.'));
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Invites</Text>
      {invites.loading ? <Loading />
        : invites.error
          ? <ErrorState message={invites.error}
              onRetry={invites.reload} />
          : data ? (<>
            <Text style={typography.small}>
              {data.pending_count} pending
              {' '}(auto invites top up to {data.pending_target})
              {data.over_pending_target
                ? ' — past the auto target' : ''}
            </Text>
            {data.invites.length === 0
              ? <Text style={typography.body}>
                  No families invited yet.
                </Text>
              : data.invites.map((row) => (
                <View key={String(row.id)} style={{ gap: 2 }}>
                  <Text style={typography.body}>
                    {displayName(row.family_name, 'A family')}
                    {' · '}
                    {row.status === 'accepted'
                      ? `accepted (${inviteRoleLabel(
                          row.accepted_role ?? row.role)})`
                      : row.status}
                    {row.source ? ` · ${row.source}` : ''}
                  </Text>
                  <Text style={typography.small}>
                    {row.status === 'pending' && row.expires_at
                      ? `Expires ${formatDate(row.expires_at.slice(0, 10))}`
                        + (row.reminders_sent
                          ? ` · ${row.reminders_sent} reminder(s) sent`
                          : '')
                      : row.terminal_reason
                        ? row.terminal_reason.replace(/_/g, ' ')
                        : ''}
                  </Text>
                </View>))}
            {future ? (<>
              <Text style={typography.heading}>Invite families</Text>
              <Text style={typography.small}>
                Longest since last Signup first. Families who
                declined, skipped or let an invite expire for this
                Signup are not shown again.
              </Text>
              {data.suggestions.length === 0
                ? <Text style={typography.body}>
                    No eligible families to suggest.
                  </Text>
                : data.suggestions.slice(0, 30).map((row) => {
                  const isSelected = selected.has(String(row.family_id));
                  return (
                    <Pressable key={String(row.family_id)}
                      accessibilityRole="checkbox"
                      accessibilityState={{ checked: isSelected }}
                      onPress={() => toggle(row.family_id)}
                      style={{ gap: 2, paddingVertical: 6 }}>
                      <Text style={typography.body}>
                        {isSelected ? '☑ ' : '☐ '}
                        {displayName(row.family_name, 'A family')}
                      </Text>
                      <Text style={typography.small}>
                        {row.never_served
                          ? 'never served'
                          : `last served ${row.days_since_last_signup ?? '?'} days ago`}
                        {` · ${row.services_last_12m ?? 0} in 12 mo`}
                        {row.auto_scheduling_on
                          ? ' · auto-scheduling on' : ''}
                      </Text>
                    </Pressable>);
                })}
              <Button
                title={selected.size
                  ? `Invite ${selected.size} selected`
                  : 'Select families to invite'}
                disabled={!selected.size || busy}
                loading={busy}
                onPress={() => void send()} />
            </>) : null}
          </>) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
    </Card>
  );
}

/** Assign/reassign/unassign cook & delivery; review applications. */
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
  const [role, setRole] = useState<ShiftRole>('cook_delivery');
  const [roleTouched, setRoleTouched] = useState(false);
  // Default to the job that is actually open: cook filled means the
  // organizer came to fill delivery (and vice versa), not to replace
  // both. Never override a job the organizer picked themselves.
  const loadedCook = shift.data?.cook_family?.id;
  const loadedDelivery = shift.data?.delivery_family?.id;
  useEffect(() => {
    if (roleTouched || !shift.data) return;
    setRole(loadedCook && !loadedDelivery ? 'delivery'
      : loadedDelivery && !loadedCook ? 'cook' : 'cook_delivery');
  }, [roleTouched, shift.data, loadedCook, loadedDelivery]);
  const [groupNearby, setGroupNearby] = useState(true);
  const [familyId, setFamilyId] = useState<Id | undefined>();
  const [poolQuery, setPoolQuery] = useState('');
  const [poolShowAll, setPoolShowAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (fn: () => Promise<unknown>, done: string,
    confirm?: [string, string, string]) => {
    if (confirm && !(await confirmAction(...confirm))) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await fn();
      setNotice(done);
      await shift.reload();
      await applications.reload();
      await pool.reload();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  if (shift.loading) return <Screen><Loading /></Screen>;
  if (shift.error || !shift.data) {
    return <Screen><ErrorState message={shift.error ?? 'Signup not found.'}
      onRetry={shift.reload} /></Screen>;
  }
  const s = shift.data;
  const sameFamilyBothJobs = Boolean(s.cook_family && s.delivery_family
    && String(s.cook_family.id) === String(s.delivery_family.id));
  const jobLabel = (job: string, family?: { name?: string } | null) => (
    family ? `${job} — ${displayName(family.name, 'family assigned')}`
      : `${job} — open`);
  const roleOptions: [ShiftRole, string][] = [
    ['cook', jobLabel('Cook', s.cook_family)],
    ['delivery', jobLabel('Delivery', s.delivery_family)],
    ['cook_delivery',
      s.cook_family && s.delivery_family
        ? (sameFamilyBothJobs
          ? `Cook + delivery — ${displayName(s.cook_family.name, 'family assigned')}`
          : 'Cook + delivery — both jobs filled')
        : s.cook_family || s.delivery_family
          ? 'Cook + delivery — one job filled'
          : 'Cook + delivery — both open'],
  ];
  // Nearby-group preview (shift detail): what grouping would add
  // on top of this shelter alone, so the toggle and the confirm
  // dialog can name the shelters and meals before anyone commits.
  const preview = s.nearby_group_preview ?? undefined;
  const soloMeals = s.meals_needed ?? 0;
  const previewShelters = preview?.shelters ?? [];
  const isThisShelter = (g: (typeof previewShelters)[number]) =>
    String(g.shift_id) === String(s.id)
    || (s.shelter?.id !== undefined
      && String(g.shelter_id) === String(s.shelter.id));
  const addedShelters = previewShelters.filter((g) => !isThisShelter(g));
  const addedMeals = preview?.added_meals
    ?? addedShelters.reduce((sum, g) => sum + (g.meals_needed ?? 0), 0);
  const groupedMeals = preview?.total_meals ?? (soloMeals + addedMeals);
  // Never fewer than this shelter plus the added ones, whichever
  // way the preview counts its shelters.
  const groupedCount = Math.max(preview?.shelter_count ?? 0,
    addedShelters.length + 1);
  const groupingAdds = addedShelters.length > 0 && addedMeals > 0;
  const shelterName = s.shelter?.name ?? 'this shelter';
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
  const toggleDescription = groupingAdds
    ? `On: this family also takes ${addedShelters.map((g) => g.name).join(' + ')}`
      + ` — ${groupedMeals} meals across ${groupedCount} shelters, cooked in one go`
      + ` with one delivery pickup. Off: ${shelterName} alone, ${soloMeals} meals.`
    : preview
      ? `No nearby unassigned shelter can join this Signup, so this`
        + ` stays ${shelterName} alone (${soloMeals} meals) either way.`
      : `On: nearby unassigned shelters that Signup join this family`
        + ` — one cooking, one delivery pickup, more meals than`
        + ` ${shelterName} alone (${soloMeals} meals). The exact`
        + ` shelters and total are shown before you confirm.`;
  const selectedFamily = familyId
    ? (pool.data ?? []).find((f) => String(f.id) === String(familyId))
    : undefined;
  // Who this assignment replaces, per job, so the confirm never
  // silently displaces a family: displaced families are messaged
  // on WhatsApp that they are no longer assigned (a family losing
  // only one of two jobs keeps the other).
  const replacedLine = (): string => {
    const jobs: [string, typeof s.cook_family][] = [];
    if (role !== 'delivery' && s.cook_family
      && String(s.cook_family.id) !== String(familyId)) {
      jobs.push(['cook', s.cook_family]);
    }
    if (role !== 'cook' && s.delivery_family
      && String(s.delivery_family.id) !== String(familyId)) {
      jobs.push(['delivery', s.delivery_family]);
    }
    if (!jobs.length) return '';
    const parts = jobs.map(([job, family]) => {
      const name = displayName(family?.name, 'the assigned family');
      const keepsOther = sameFamilyBothJobs && role !== 'cook_delivery';
      // Delivery on a grouped Signup is one run for the whole group.
      const scope = job === 'delivery' && s.linked_shifts?.length
        ? 'for this grouped Signup' : `for ${shelterName}`;
      return keepsOther
        ? `${name} will no longer ${job === 'cook' ? 'cook' : 'deliver'} ${scope} `
          + `but keeps the ${job === 'cook' ? 'delivery' : 'cook'} job`
        : `${name} will no longer ${job === 'cook' ? 'cook' : 'deliver'} ${scope}`;
    });
    const names = [...new Set(jobs.map(([, f]) => displayName(
      f?.name, 'the assigned family')))];
    return ` This replaces ${names.join(' and ')}: ${parts.join('; ')}. `
      + `${names.length === 1 ? 'They' : 'Each of them'} will be `
      + 'messaged on WhatsApp about the change.';
  };
  const assignConfirm = (): [string, string, string] => {
    const who = selectedFamily
      ? displayName(selectedFamily.name) : 'This family';
    const when = formatDate(s.date);
    if (role !== 'cook_delivery') {
      return [
        `Assign ${who} to ${role === 'cook' ? 'cook' : 'deliver'}?`,
        `${who} will ${role === 'cook' ? 'cook' : 'deliver'} for `
        + `${shelterName} on ${when} (${soloMeals} meals). Nearby `
        + 'shelters are only grouped on a cook + delivery '
        + 'assignment, so no other shelter is added. They will be '
        + 'messaged on WhatsApp about this Signup.' + replacedLine(),
        'Assign',
      ];
    }
    if (groupNearby && groupingAdds) {
      return [
        `Assign ${who} — ${groupedMeals} meals, ${groupedCount} shelters?`,
        `${who} will cook and deliver on ${when} for all of these `
        + `shelters together:\n`
        + `• ${shelterName} (${soloMeals} meals)\n`
        + addedShelters.map((g) => `• ${previewLine(g)}`).join('\n')
        + `\nTotal: ${groupedMeals} meals across ${groupedCount} `
        + `shelters, instead of ${soloMeals} meals for `
        + `${shelterName} alone (+${addedMeals} meals added). `
        + 'One cooking, one cook-together Signup, one delivery '
        + 'pickup at their place. They will be messaged on '
        + 'WhatsApp about this Signup.' + replacedLine(),
        `Assign ${groupedMeals} meals`,
      ];
    }
    return [
      `Assign ${who} — ${soloMeals} meals, ${shelterName} only?`,
      `${who} will cook and deliver on ${when} for ${shelterName} `
      + `alone: ${soloMeals} meals total. `
      + (groupNearby
        ? 'No nearby shelter is being added to this Signup. '
        : groupingAdds
          ? `Nearby shelters are not included: grouping would add `
            + `${addedShelters.map((g) => g.name).join(' + ')} for `
            + `${groupedMeals} meals across ${groupedCount} shelters. `
            + 'Turn the nearby-shelters switch on if you want that. '
          : 'No nearby shelter is being added to this Signup. ')
      + 'They will be messaged on WhatsApp about this Signup.'
      + replacedLine(),
      `Assign ${soloMeals} meals`,
    ];
  };
  const assignMeals = role === 'cook_delivery' && groupNearby
    && groupingAdds ? groupedMeals : soloMeals;
  return (
    <Screen footer={String(s.date) >= localTodayISO() ? (
      <Button loading={busy} disabled={!familyId}
        title={familyId
          ? `Assign ${displayName(selectedFamily?.name)} · ${assignMeals} meals`
          : 'Pick a family above to assign'}
        onPress={() => familyId && void act(
          () => api.assignShift(shiftId, familyId, role,
            role === 'cook_delivery' && groupNearby),
          role === 'cook_delivery' && groupNearby && groupingAdds
            ? `Assignment saved: ${groupedMeals} meals across ${groupedCount} shelters. The family is notified on WhatsApp.`
            : 'Assignment saved. The family is notified on WhatsApp.',
          assignConfirm())} />
    ) : undefined}>
      <Text style={typography.title}>{s.shelter?.name ?? 'Signup'}</Text>
      <Text style={typography.body}>
        {formatDate(s.date)}
        {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
        {s.linked_shifts?.length && s.total_meals
          ? ` · ${s.total_meals} meals total`
          : s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
        {s.lifecycle_label ? ` · ${s.lifecycle_label}` : ''}
      </Text>
      {s.linked_shifts?.length ? (
        <Text style={typography.small}>
          One grouped Signup: {s.shelter?.name} ({s.meals_needed})
          {s.linked_shifts.map((g) => ` + ${g.name} (${g.meals_needed})`).join('')}.
          Menu, cook-together, delivery, pics and post live on this primary
          Signup. Unassigning the cook here detaches this shelter;
          the linked shelters keep their host.
        </Text>
      ) : null}
      <Text style={typography.heading}>Asks to serve</Text>
      {applications.loading ? <Loading />
        : applications.error
          ? <ErrorState message={applications.error} onRetry={applications.reload} />
          : (applications.data ?? []).length === 0
            ? <EmptyState title="No asks to serve for this Signup"
                message="Next: assign a family above — fair turns are shown next to each name." />
            : (applications.data ?? []).map((a) => (
              <ApplicationCard key={String(a.id)} application={a}
                fairnessLabel={(pool.data ?? []).find(
                  (f) => String(f.id) === String(a.family?.id))?.fairnessLabel}
                onDone={async () => {
                  await applications.reload();
                  await shift.reload();
                  await pool.reload();
                }} />))}
      {(s.offers ?? []).filter((o) => o.status === 'offered').length ? (
        <Card>
          <Text style={typography.heading}>Offered, waiting for a reply</Text>
          {(s.offers ?? []).filter((o) => o.status === 'offered').map((o) => (
            <View key={String(o.id)} style={{ gap: 4 }}>
              <Text style={typography.body}>
                Offered to {displayName(o.family?.name, 'a family')}
                {o.expires_at
                  ? ` · expires ${formatDate(o.expires_at.slice(0, 10))}` : ''}
              </Text>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                <Button title="Nudge" variant="secondary" disabled={busy}
                  onPress={() => void act(async () => {
                    const r = await api.nudgeOffer(o.id);
                    if (r.blocked_reason) throw new Error(r.blocked_reason);
                  }, 'Nudge sent.')} />
                <Button title="Withdraw offer" variant="ghost" disabled={busy}
                  onPress={() => void act(
                    () => api.withdrawOffer(o.id),
                    'Offer withdrawn. This Signup is open again.',
                    ['Withdraw this offer?',
                      'The family will be told the offer is withdrawn.',
                      'Withdraw'])} />
                <Button title="Reassign" variant="ghost" disabled={busy}
                  onPress={() => void act(
                    () => api.withdrawOffer(o.id),
                    'Offer withdrawn. Pick a family below to assign.',
                    ['Reassign this Signup?',
                      'The current offer is withdrawn first, then you pick the new family below.',
                      'Withdraw and reassign'])} />
              </View>
            </View>
          ))}
        </Card>
      ) : null}
      <InviteFamiliesCard shiftId={shiftId}
        future={String(s.date) >= localTodayISO()} />
      <InviteLinksCard shiftId={shiftId}
        future={String(s.date) >= localTodayISO()} />
      <Card>
        <Text style={typography.heading}>Current assignment</Text>
        <Text style={typography.body}>Cook: {s.cook_family ? displayName(s.cook_family.name, 'host family') : 'open'}</Text>
        <Text style={typography.body}>Delivery: {s.delivery_family ? displayName(s.delivery_family.name, 'delivery family') : 'open'}</Text>
        {s.pending_applications !== undefined
          ? <Text style={typography.small}>{s.pending_applications} families asked to serve</Text> : null}
        {s.open_replacements !== undefined
          ? <Text style={typography.small}>{s.open_replacements} open substitutes</Text> : null}
        <Text style={typography.body}>
          Menu: {s.menu_names?.length ? s.menu_names.join(', ') : 'not chosen yet'}
        </Text>
        {s.cook_family && String(s.date) >= localTodayISO() ? (
          <Button title={s.menu_names?.length ? 'Change menu' : 'Choose menu'}
            variant="secondary"
            onPress={() => navigation.navigate('MenuPartyCard', { shiftId })} />
        ) : (
          <Text style={typography.small}>
            {s.cook_family
              ? 'This Signup has passed — menu can no longer be chosen.'
              : 'Assign a host family first, then choose the menu together.'}
          </Text>
        )}
        {s.party_id ? (
          <Button title="View cook-together Signup / invite card" variant="secondary"
            onPress={() => navigation.navigate('PartyDetail',
              { partyId: s.party_id! })} />
        ) : null}
        {String(s.date) >= localTodayISO() && s.cook_family && s.delivery_family ? (<>
          <Button title="Unassign cook + delivery" variant="secondary"
            disabled={busy}
            onPress={() => void act(
              () => api.unassignShift(shiftId, 'cook_delivery'),
              'Cook and delivery jobs freed.',
              ['Unassign cook + delivery?',
                sameFamilyBothJobs
                  ? `${displayName(s.cook_family!.name, 'The host family')} will no longer cook or deliver this Signup. Both jobs are freed together, and this Signup needs a family again.`
                  : `${displayName(s.cook_family!.name, 'The cook family')} will no longer cook and ${displayName(s.delivery_family!.name, 'the delivery family')} will no longer deliver this Signup. Both jobs are freed together, and this Signup needs a family again.`,
                'Unassign both'])} />
          <TextLink title="Unassign cook only" disabled={busy}
            onPress={() => void act(() => api.unassignShift(shiftId, 'cook'),
              'Cook job freed. Delivery stays assigned.',
              ['Free the cook job only?', 'The family will no longer be assigned to cook this Signup. Delivery stays as it is.', 'Free cook job'])} />
          <TextLink title="Unassign delivery only" disabled={busy}
            onPress={() => void act(() => api.unassignShift(shiftId, 'delivery'),
              'Delivery job freed. Cook stays assigned.',
              ['Free the delivery job only?', 'The family will no longer be assigned to deliver this Signup. The cook stays as it is.', 'Free delivery job'])} />
        </>) : String(s.date) >= localTodayISO() ? (<>
          {s.cook_family ? (
            <Button title="Unassign cook" variant="ghost" disabled={busy}
              onPress={() => void act(() => api.unassignShift(shiftId, 'cook'),
                'Cook job freed.',
                ['Free the cook job?', 'The family will no longer be assigned to cook this Signup.', 'Free job'])} />
          ) : null}
          {s.delivery_family ? (
            <Button title="Unassign delivery" variant="ghost" disabled={busy}
              onPress={() => void act(() => api.unassignShift(shiftId, 'delivery'),
                'Delivery job freed.',
                ['Free the delivery job?', 'The family will no longer be assigned to deliver this Signup.', 'Free job'])} />
          ) : null}
        </>) : null}
      </Card>
      {String(s.date) < localTodayISO() ? (
        <Card><Text style={typography.body}>
          This Signup has passed, so it can no longer be assigned or
          confirmed. Waiting-for-pics and ready-for-post steps still work
          from Signups / Thank-you posts.
        </Text></Card>
      ) : (
      <Card>
        <Text style={typography.heading}>Assign / reassign</Text>
        <Text style={typography.small}>
          Cook and delivery are separate jobs; one family may hold both.
          {s.cook_family && !s.delivery_family
            ? ' Delivery is the open job, so it is picked below.'
            : s.delivery_family && !s.cook_family
              ? ' Cook is the open job, so it is picked below.'
              : s.cook_family && s.delivery_family
                ? ' Both jobs are filled; assigning replaces the family named in the confirm.'
                : ' Both jobs are open.'}
          {' '}Assigning syncs the Signup invitation, delivery and cook-together Signup.
        </Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {roleOptions.map(([value, label]) => (
            <Chip key={value} label={label} selected={role === value}
              onPress={() => { setRole(value); setRoleTouched(true); }} />
          ))}
        </View>
        {role === 'cook_delivery' ? (<>
          <ToggleRow label="Also assign nearby shelters (within 10 miles)"
            value={groupNearby} onChange={setGroupNearby}
            description={toggleDescription} />
          {groupingAdds ? (
            <Text style={typography.small}>
              {groupNearby ? 'Grouped: ' : 'If turned on: '}
              {shelterName} ({soloMeals} meals)
              {addedShelters.map((g) => ` + ${previewLine(g)}`).join('')}
              {' '}= {groupedMeals} meals across {groupedCount} shelters.
            </Text>
          ) : null}
        </>) : (
          <Text style={typography.small}>
            Nearby shelters group onto one family only on a cook +
            delivery assignment. This assigns {shelterName} alone
            ({soloMeals} meals).
          </Text>
        )}
        <Text style={typography.small}>{pool.note}</Text>
        {pool.loading ? <Loading />
          : pool.error ? <ErrorState message={pool.error} onRetry={pool.reload} />
          : (pool.data ?? []).length === 0
            ? <EmptyState title="No families to assign"
                message="No volunteer families yet. Next: add volunteers, then assign here."
                actionTitle="Add volunteers"
                onAction={() => navigation.navigate('Volunteers')} />
            : (<>
              <TextField label="Search families" value={poolQuery}
                onChangeText={setPoolQuery}
                placeholder="Name, member, phone, main shelter"
                autoCapitalize="none" />
              {(() => {
                const q = poolQuery.trim().toLowerCase();
                const digits = q.replace(/\D/g, '');
                const filtered = (pool.data ?? []).filter((f) => !q
                  || f.name.toLowerCase().includes(q)
                  || (f.memberNames ?? []).some(
                    (n) => n.toLowerCase().includes(q))
                  || (f.mainShelterName ?? '').toLowerCase().includes(q)
                  || (f.distinguish ?? '').toLowerCase().includes(q)
                  || (digits.length >= 3 && (f.memberPhones ?? []).some(
                    (p) => p.replace(/\D/g, '').includes(digits))));
                const shown = poolShowAll ? filtered : filtered.slice(0, 10);
                return (<>
                  {shown.map((f) => (
                    <Chip key={String(f.id)}
                      label={f.placeholder
                        ? `Name not added yet (${f.distinguish}) — add their name in Volunteers before assigning`
                        : `${displayName(f.name)}${f.autoOn ? ' · auto-scheduling on' : ''}${f.distinguish ? ` · ${f.distinguish}` : ''} · ${f.fairnessLabel}${f.detail ? ` · ${f.detail}` : ''}`}
                      selected={String(familyId) === String(f.id)}
                      onPress={f.placeholder ? undefined : () => setFamilyId(f.id)} />
                  ))}
                  {filtered.length > 10 ? (
                    <Button title={poolShowAll ? 'Show fewer'
                      : `Show more (${filtered.length - 10} more)`}
                      variant="secondary"
                      onPress={() => setPoolShowAll(!poolShowAll)} />
                  ) : null}
                </>);
              })()}
              </>)}
        {familyId ? (() => {
          const selected = (pool.data ?? []).find(
            (f) => String(f.id) === String(familyId));
          const counts = (pool.data ?? [])
            .map((f) => f.servicesLast12m ?? 0).sort((x, y) => x - y);
          const median = counts.length
            ? counts[Math.floor(counts.length / 2)] : 0;
          return selected ? (
            <Text style={typography.small}>
              Fair turn check: {displayName(selected.name)} —{' '}
              {selected.fairnessLabel}. Typical family here served{' '}
              {median} in 12 mo; fewer means due a turn sooner.
              {(selected.servicesLast12m ?? 0) > median + 1
                ? ' This family has served more than most — consider a family higher in the list.'
                : ''}
            </Text>
          ) : null;
        })() : null}
      </Card>
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <SignupExceptionsCard shiftId={shiftId} date={String(s.date)}
        stage={s.lifecycle_stage} hasCook={Boolean(s.cook_family)}
        busy={busy}
        onDone={async () => {
          await shift.reload(); await applications.reload();
          await pool.reload();
        }} />
      <Button title="Delete Signup" variant="danger" disabled={busy}
        onPress={() => void (async () => {
          setError(undefined);
          try {
            if (await deleteShiftWithGuard(shiftId)) navigation.goBack();
          } catch (e) { setError(errText(e, 'Could not delete that Signup.')); }
        })()} />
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
        onPress={() => navigation.navigate('PhotoUpload',
          { shiftId: item.shift_id })} />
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
      <Button title="Open Signup" variant="ghost"
        onPress={() => navigation.navigate('ShiftManage',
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
    tab?: QueueTab } } },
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
    .filter((i) => i.date <= localTodayISO());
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
