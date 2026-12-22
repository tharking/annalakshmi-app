import React, { useState } from 'react';
import { displayName, isUnnamed } from '../utils/displayName';
import { Image, Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api, ApiError } from '../api/client';
import type {
  HomeLifecycleItem, Id, Recognition, ShiftApplication, ShiftQueueItem,
  ShiftRole,
  SundayExceptionKind,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, FilterRow,
  Loading, Notice, Screen, TextField, TextLink, ToggleRow,
} from '../components/ui';
import { GenerateSundaysButton } from '../components/GenerateSundays';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';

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
  /** City/area, members, joined date, mapped shelters — tells
   * same-named (or unnamed) families apart without phone/email. */
  distinguish?: string;
}

const fairnessLabelFor = (services?: number, lastServed?: string | null,
  upcoming?: number, extra?: { target?: number; distanceLabel?: string;
    prefers?: boolean }) => [
  services === undefined ? null
    : services === 0 ? 'not served in 12 mo'
    : `${services} served in 12 mo${extra?.target ? ` of ${extra.target}/yr` : ''}`,
  lastServed ? `last ${formatDate(lastServed)}` : 'never served',
  upcoming ? `${upcoming} upcoming` : null,
  extra?.prefers ? 'prefers this shelter' : extra?.distanceLabel,
].filter(Boolean).join(' · ');

/**
 * Families an organizer can assign or map from, with fairness shown
 * at assign time. Fairness fields come from the API when present
 * (member rows / application rows); otherwise they are computed
 * from what is available: awards (services in 12 mo, last served)
 * plus the Sundays list (past assignments, upcoming assignments).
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
      if (here?.is_active && here.preferred) {
        rank = 0; detail = 'preferred here';
      } else if (here?.is_active && here.eligible) {
        rank = 1; detail = 'mapped here';
      } else if (here?.is_active) {
        rank = 4; detail = 'mapped here, not eligible';
      } else if (here) {
        rank = 5; detail = 'left this shelter';
      } else if (elsewhere.length) {
        detail = `mapped to ${elsewhere.map(s => s.shelter_name).join(', ')}`;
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
        [m.family?.city, m.family?.area].filter(Boolean).join(', '),
        m.family?.member_count
          ? `${m.family.member_count} member${m.family.member_count === 1 ? '' : 's'}` : '',
        m.created_at ? `joined ${formatDate(m.created_at.slice(0, 10))}` : '',
        mappings.filter((x) => x.is_active).length
          ? `mapped: ${mappings.filter((x) => x.is_active)
            .map((x) => x.shelter_name).join(', ')}` : 'not mapped anywhere',
      ].filter(Boolean).join(' · ');
      return [{
        rank,
        family: {
          id, name: rawName,
          placeholder: isUnnamed(rawName), distinguish,
          detail, mappedHere: Boolean(here?.is_active),
          servicesLast12m, lastServed, upcomingAssignments,
          fairnessLabel: m.fairness_note
            ?? fairnessLabelFor(servicesLast12m, lastServed, upcomingAssignments, {
              target: m.fairness?.target_services_per_year,
              distanceLabel: m.fairness?.distance?.label,
              prefers: m.fairness?.distance?.prefers_this_shelter,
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
    note: 'Fair turns first: within each group, families who served least in the last 12 months are listed first. Counts come from the API when sent, otherwise from awards + Sundays.',
  };
}

/** Delete a Sunday, honouring the confirmed-assignment guard: a 409
 * means confirmed families exist; force only after explicit confirm. */
export async function deleteShiftWithGuard(shiftId: Id): Promise<boolean> {
  const ok = await confirmAction('Delete this Sunday?',
    'The Sunday, its asks to serve and Sunday invitations will be removed.', 'Delete Sunday');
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

type Section = 'Sundays' | 'asks to serve' | 'volunteers' | 'menus' | 'closure';

/** Organizer (own shelter) / organizer shelter management. */
export function ShelterManageScreen(
  { route }: { route: { params: { shelterId: Id; shelterName?: string } } },
) {
  const navigation = useNav();
  const { shelterId, shelterName } = route.params;
  const [section, setSection] = useState<Section>('Sundays');
  const sections: [Section, string][] = [
    ['Sundays', 'Sundays'], ['asks to serve', 'Asks to serve'],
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
        <Chip label="Ready / waiting queue" onPress={() => navigation.navigate(
          'RecognitionQueue', { shelterId, shelterName })} />
        <Chip label="Organizers" onPress={() => navigation.navigate(
          'Coordinators', { shelterId, shelterName })} />
        <Chip label="Edit shelter" onPress={() => navigation.navigate(
          'ShelterEdit', { shelterId })} />
      </View>
      {section === 'Sundays' ? <ShiftsSection shelterId={shelterId} /> : null}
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

/** Shelter closed / renovation: cancel upcoming Sundays (families
 * notified) and deactivate until reopened in Edit shelter. */
function ShelterClosureSection({ shelterId, shelterName }: {
  shelterId: Id; shelterName?: string;
}) {
  const navigation = useNav();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const close = async () => {
    const ok = await confirmAction(
      `Close ${shelterName ?? 'this shelter'}?`,
      'Upcoming Sundays here will be cancelled and assigned families '
      + 'notified. The shelter becomes inactive (hidden from signup '
      + 'and scheduling) until an organizer reopens it in Edit '
      + 'shelter. Past Sundays and history stay.',
      'Close shelter');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.shelterClosure(shelterId, note);
      setNotice(
        `${result.shelter_name} closed. `
        + `${result.cancelled_count} upcoming Sunday(s) cancelled.`);
    } catch (e) {
      setError(errText(e, 'Could not close the shelter.'));
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>Shelter closure</Text>
      <Text style={typography.body}>
        Use this when the shelter closes or renovates. For one Sunday
        only, open that Sunday and use Shelter closed that Sunday.
      </Text>
      <TextField label="Reason (optional, kept in shelter notes)"
        value={note} onChangeText={setNote}
        placeholder="e.g. Renovation until March" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Close shelter and cancel upcoming Sundays"
        variant="danger" loading={busy} onPress={() => void close()} />
      <Button title="Reopen / edit shelter" variant="ghost"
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
      setError('Enter the Sunday date as YYYY-MM-DD.'); return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const shift = await api.createShift({
        shelter_id: shelterId, date: date.trim(),
        ...(meals.trim() ? { meals_needed: Number(meals) } : {}),
      });
      setNotice(`Sunday added for ${formatDate(shift.date)}. It inherits the shelter menu. Find it in Sundays.`);
      setDate(''); setMeals('');
    } catch (e) { setError(errText(e, 'Could not add that Sunday.')); }
    finally { setBusy(false); }
  };
  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Sundays</Text>
      <Text style={typography.small}>
        This shelter&apos;s Sundays live in the one Sundays list,
        filtered to this shelter. Tap a Sunday there to assign,
        reassign, review asks, or delete it.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="See this shelter's Sundays"
        onPress={() => navigation.navigate('Tabs', {
          screen: 'Shifts',
          params: { filter: 'all', shelterId: String(shelterId) },
        })} />
      <GenerateSundaysButton shelterId={shelterId} />
      <Card>
        <Text style={typography.heading}>Add a Sunday</Text>
        <TextField label="Date (YYYY-MM-DD)" value={date} onChangeText={setDate}
          autoCapitalize="none" placeholder="2026-12-27" />
        <TextField label="Meals needed (optional, defaults to shelter)" value={meals}
          onChangeText={setMeals} keyboardType="number-pad" />
        <Button title="Add Sunday" variant="secondary" onPress={add} loading={busy} />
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
        : `${application.family?.name ?? 'This family'} will not be assigned this Sunday.`,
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
                distanceLabel: application.fairness?.distance?.label,
                prefers: application.fairness?.distance?.prefers_this_shelter })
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
                message="Volunteer asks to serve for this shelter's open Sundays will appear here. Assign a family from Sundays instead."
                actionTitle="See open Sundays"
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
  const mappings = useAsync(
    () => api.shelterVolunteers(shelterId), [shelterId]);
  const pool = useVolunteerPool(shelterId);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (key: string, fn: () => Promise<unknown>, done?: string) => {
    setBusyId(key); setError(undefined); setNotice(undefined);
    try {
      await fn();
      if (done) setNotice(done);
      await mappings.reload();
      await pool.reload();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };
  const mappedIds = new Set((mappings.data ?? []).map((m) => String(m.family)));
  const unmapped = (pool.data ?? []).filter((f) => !mappedIds.has(String(f.id)));

  return (
    <View style={{ gap: 12 }}>
      <Text style={typography.heading}>Shelter volunteers (scheduling mapping)</Text>
      <Text style={typography.small}>
        Mapped eligible families rank ahead in scheduling; preferred
        families rank first. Ineligible families are excluded.
      </Text>
      {mappings.loading ? <Loading />
        : mappings.error ? <ErrorState message={mappings.error} onRetry={mappings.reload} />
        : (mappings.data ?? []).length === 0
          ? <EmptyState title="No families mapped yet"
              message="Next: map program volunteer families below, or families can join this shelter themselves." />
          : (mappings.data ?? []).map((m) => (
            <Card key={String(m.id)}>
              <Text style={typography.body}>{displayName(m.family_name)}</Text>
              <Text style={typography.small}>
                {[m.family_area, m.primary_phone].filter(Boolean).join(' · ')}
                {m.source ? ` · via ${m.source}` : ''}
              </Text>
              {m.fairness ? (
                <Text style={typography.small}>
                  Fair turn: {fairnessLabelFor(
                    m.fairness.services_last_12m ?? m.fairness.services_12m,
                    m.fairness.last_served,
                    m.fairness.has_upcoming_accepted_shift ? 1 : 0,
                    { target: m.fairness.target_services_per_year,
                      distanceLabel: m.fairness.distance?.label,
                      prefers: m.fairness.distance?.prefers_this_shelter })}
                </Text>
              ) : null}
              <ToggleRow label="Eligible for scheduling" value={m.eligible}
                onChange={(v) => void act(String(m.id),
                  () => api.updateShelterVolunteer(shelterId, m.family,
                    { eligible: v }))} />
              <ToggleRow label="Preferred" value={m.preferred}
                onChange={(v) => void act(String(m.id),
                  () => api.updateShelterVolunteer(shelterId, m.family,
                    { preferred: v }))} />
              <Button title="Remove mapping" variant="danger"
                disabled={busyId === String(m.id)}
                onPress={() => void act(String(m.id),
                  () => api.removeShelterVolunteer(shelterId, m.family),
                  'Mapping removed.')} />
            </Card>))}
      <Card>
        <Text style={typography.heading}>Map a family to this shelter</Text>
        <Text style={typography.small}>
          Program volunteer families not yet mapped here.
        </Text>
        {pool.loading ? <Loading />
          : pool.error ? <ErrorState message={pool.error} onRetry={pool.reload} />
          : unmapped.length === 0
            ? <Text style={typography.small}>
                Every program volunteer family is already mapped here.
              </Text>
            : unmapped.map((f) => (
              <Button key={String(f.id)} variant="secondary"
                title={f.placeholder
                  ? `Name not added yet (${f.distinguish}) — add name first`
                  : `Map ${displayName(f.name)}${f.distinguish ? ` · ${f.distinguish}` : ''}${f.detail ? ` (${f.detail})` : ''}`}
                disabled={busyId === String(f.id) || f.placeholder}
                onPress={() => void act(String(f.id),
                  () => api.addShelterVolunteer(shelterId,
                    { family_id: f.id, eligible: true }),
                  `${f.name} mapped to this shelter.`)} />
            ))}
      </Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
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
        Selected from the shared menu library. New Sundays inherit this
        menu; serves can be overridden per shelter.
      </Text>
      {selections.loading ? <Loading />
        : selections.error
          ? <ErrorState message={selections.error} onRetry={selections.reload} />
          : (selections.data ?? []).length === 0
            ? <EmptyState title="No menu selected yet"
                message="Next: add items from the menu library below — new Sundays inherit them." />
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
                <TextField label="Serves override (blank = library serves)"
                  value={overrides[String(s.id)]
                    ?? (s.serves_override ? String(s.serves_override) : '')}
                  onChangeText={(v) => setOverrides(
                    (o) => ({ ...o, [String(s.id)]: v }))}
                  keyboardType="number-pad" />
                <Button title="Save override" variant="secondary"
                  disabled={busyId === String(s.id)}
                  onPress={() => void act(String(s.id), () => {
                    const raw = (overrides[String(s.id)] ?? (s.serves_override ? String(s.serves_override) : '')).trim();
                    if (raw && (!Number.isFinite(Number(raw)) || Number(raw) <= 0)) throw new Error('Serves override must be a positive number, or blank.');
                    return api.updateShelterMenu(shelterId, s.id, {
                      serves_override: raw ? Number(raw) : null,
                    });
                  }, 'Serves override saved.')} />
                <Button title="Remove from shelter menu" variant="danger"
                  disabled={busyId === String(s.id)}
                  onPress={() => void act(String(s.id),
                    () => api.removeShelterMenu(shelterId, s.id),
                    'Removed from this shelter menu.')} />
              </Card>))}
      <Text style={typography.heading}>Menu library</Text>
      {library.loading ? <Loading />
        : library.error ? <ErrorState message={library.error} onRetry={library.reload} />
        : (library.data ?? []).length === 0
          ? <EmptyState title="Menu library is empty"
              message="Next: open a Sunday's menu and add a menu item there; it joins this library for everyone." />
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
  const [groupNearby, setGroupNearby] = useState(true);
  const [familyId, setFamilyId] = useState<Id | undefined>();
  const [poolQuery, setPoolQuery] = useState('');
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
    return <Screen><ErrorState message={shift.error ?? 'Sunday not found.'}
      onRetry={shift.reload} /></Screen>;
  }
  const s = shift.data;
  const roleOptions: [ShiftRole, string][] = [
    ['cook', 'Cook'], ['delivery', 'Delivery'], ['cook_delivery', 'Cook + delivery'],
  ];
  return (
    <Screen>
      <Text style={typography.title}>{s.shelter?.name ?? 'Sunday'}</Text>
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
          One grouped Sunday: {s.shelter?.name} ({s.meals_needed})
          {s.linked_shifts.map((g) => ` + ${g.name} (${g.meals_needed})`).join('')}.
          Menu, party, delivery, pics and post live on this primary
          Sunday. Unassigning the cook here detaches this shelter;
          the linked shelters keep their host.
        </Text>
      ) : null}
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
              ? 'This Sunday has passed — menu can no longer be chosen.'
              : 'Assign a host family first, then choose the menu together.'}
          </Text>
        )}
        {s.party_id ? (
          <Button title="View cook-together Sunday / invite card" variant="secondary"
            onPress={() => navigation.navigate('PartyDetail',
              { partyId: s.party_id! })} />
        ) : null}
        <Button title="Unassign cook" variant="ghost" disabled={busy || !s.cook_family}
          onPress={() => void act(() => api.unassignShift(shiftId, 'cook'),
            'Cook job freed.',
            ['Free the cook job?', 'The family will no longer be assigned to cook this Sunday.', 'Free job'])} />
        <Button title="Unassign delivery" variant="ghost"
          disabled={busy || !s.delivery_family}
          onPress={() => void act(() => api.unassignShift(shiftId, 'delivery'),
            'Delivery job freed.',
            ['Free the delivery job?', 'The family will no longer be assigned to deliver this Sunday.', 'Free job'])} />
      </Card>
      {String(s.date) < localTodayISO() ? (
        <Card><Text style={typography.body}>
          This Sunday has passed, so it can no longer be assigned or
          confirmed. Waiting-for-pics and ready-for-post steps still work
          from Sundays / Thank-you posts.
        </Text></Card>
      ) : (
      <Card>
        <Text style={typography.heading}>Assign / reassign</Text>
        <Text style={typography.small}>
          Cook and delivery are separate jobs; one family may hold both.
          Assigning syncs the Sunday invitation, delivery and cook-together Sunday.
        </Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {roleOptions.map(([value, label]) => (
            <Chip key={value} label={label} selected={role === value}
              onPress={() => setRole(value)} />
          ))}
        </View>
        {role === 'cook_delivery' ? (
          <ToggleRow label="Also assign nearby shelters (within 10 miles)"
            value={groupNearby} onChange={setGroupNearby}
            description="Same host cooks all meals in one go, one cooking party, one delivery pickup at the host family's place." />
        ) : null}
        <Text style={typography.small}>{pool.note}</Text>
        {pool.loading ? <Loading />
          : pool.error ? <ErrorState message={pool.error} onRetry={pool.reload} />
          : (pool.data ?? []).length === 0
            ? <EmptyState title="No families to assign"
                message="No volunteer families in this program yet. Next: add volunteers, then assign here."
                actionTitle="Add volunteers"
                onAction={() => navigation.navigate('Volunteers')} />
            : (<>
              <TextField label="Search families" value={poolQuery}
                onChangeText={setPoolQuery} placeholder="Type a name" autoCapitalize="none" />
              {(pool.data ?? []).filter((f) => !poolQuery.trim()
                || f.name.toLowerCase().includes(poolQuery.trim().toLowerCase())
                || (f.distinguish ?? '').toLowerCase()
                  .includes(poolQuery.trim().toLowerCase()))
                .slice(0, 30).map((f) => (
              <Chip key={String(f.id)}
                label={f.placeholder
                  ? `Name not added yet (${f.distinguish}) — add their name in Volunteers before assigning`
                  : `${displayName(f.name)}${f.distinguish ? ` · ${f.distinguish}` : ''} · ${f.fairnessLabel}${f.detail ? ` · ${f.detail}` : ''}`}
                selected={String(familyId) === String(f.id)}
                onPress={f.placeholder ? undefined : () => setFamilyId(f.id)} />
              ))}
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
        <Button title={familyId ? "Assign selected family" : "Pick a family above to assign"} loading={busy} disabled={!familyId}
          onPress={() => familyId && void act(
            () => api.assignShift(shiftId, familyId, role, groupNearby),
            'Assignment saved. The family is notified on WhatsApp.',
            ['Assign this family?', 'They will be messaged on WhatsApp about this Sunday.', 'Assign'])} />
      </Card>
      )}
      <Text style={typography.heading}>Asks to serve</Text>
      {applications.loading ? <Loading />
        : applications.error
          ? <ErrorState message={applications.error} onRetry={applications.reload} />
          : (applications.data ?? []).length === 0
            ? <EmptyState title="No asks to serve for this Sunday"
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
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <SundayExceptionsCard shiftId={shiftId} date={String(s.date)}
        stage={s.lifecycle_stage} hasCook={Boolean(s.cook_family)}
        busy={busy}
        onDone={async () => {
          await shift.reload(); await applications.reload();
          await pool.reload();
        }} />
      <Button title="Delete Sunday" variant="danger" disabled={busy}
        onPress={() => void (async () => {
          setError(undefined);
          try {
            if (await deleteShiftWithGuard(shiftId)) navigation.goBack();
          } catch (e) { setError(errText(e, 'Could not delete that Sunday.')); }
        })()} />
    </Screen>
  );
}

/** Host cancel / no-show / shelter closure for one Sunday. */
function SundayExceptionsCard({ shiftId, date, stage, hasCook, busy,
  onDone }: {
  shiftId: Id; date: string; stage?: string; hasCook: boolean;
  busy: boolean; onDone: () => Promise<void>;
}) {
  const [note, setNote] = useState('');
  const [acting, setActing] = useState<SundayExceptionKind | undefined>();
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
            ? 'This Sunday is cancelled.'
            : 'This Sunday is already ready/completed, so host '
              + 'cancel, no-show and closure no longer apply.'}
        </Text>
      </Card>
    );
  }
  const run = async (kind: SundayExceptionKind, title: string,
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
      <TextField label="Note (optional, kept on this Sunday)"
        value={note} onChangeText={setNote}
        placeholder="e.g. Family emergency / shelter renovation" />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {!past && hasCook ? (
        <Button title="Host family cancelled" variant="secondary"
          loading={acting === 'host_cancel'} disabled={busy}
          onPress={() => void run('host_cancel',
            'Host family cancelled?',
            'The cook job frees up and this Sunday goes back to '
            + 'Needs a family, so asks and alternates can fill it. '
            + 'The family is notified.',
            'Record cancel',
            'Recorded. This Sunday needs a family again.')} />
      ) : null}
      {pastOrToday && hasCook ? (
        <Button title="Host family did not show" variant="secondary"
          loading={acting === 'no_show'} disabled={busy}
          onPress={() => void run('no_show',
            'Record a no-show?',
            'This Sunday is cancelled with no service credit. '
            + 'Follow up with the family directly.',
            'Record no-show',
            'No-show recorded. No service credit was given.')} />
      ) : null}
      <Button title="Shelter closed that Sunday" variant="danger"
        loading={acting === 'shelter_closure'} disabled={busy}
        onPress={() => void run('shelter_closure',
          'Shelter closed that Sunday?',
          'This Sunday is cancelled and assigned families are '
          + 'notified. For a longer closure, use Manage shelter '
          + 'Closure.',
          'Cancel Sunday',
          'Sunday cancelled and families notified.')} />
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
        {[post.shelter_name, post.family_name ? displayName(post.family_name, 'host family') : null, post.award_tier]
          .filter(Boolean).join(' · ')}
      </Text>
      {post.status ? <Chip label={post.status} selected={post.status === 'approved'} /> : null}
      {post.body ? <Text style={typography.body}>{post.body}</Text> : null}
      {post.rejection_reason
        ? <Text style={typography.small}>Rejected: {post.rejection_reason}</Text> : null}
      {editing ? (
        <>
          <TextField label="Title" value={title} onChangeText={setTitle} />
          <TextField label="Post text" value={body} onChangeText={setBody} multiline />
          <Button title="Save edit" loading={busy} onPress={() => void act(async () => {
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
          return 'Approved. It can now be published.';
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
  const checklist = item.checklist ?? [];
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
      setNotice(result.notification.status === 'blocked'
        ? `Nudge blocked by WhatsApp policy (${result.notification.blocked_reason ?? 'not sent'}). `
          + 'Check their WhatsApp permission, or contact them directly.'
        : result.detail);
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
        {item.shelter_name} · {formatDate(item.date)}
      </Text>
      <Text style={typography.small}>
        Host: {displayName(item.family_name, 'host family')} ·{' '}
        {item.photo_count} pic{item.photo_count === 1 ? '' : 's'}
        {item.last_nudged_at
          ? ` · last nudged ${formatDate(item.last_nudged_at.slice(0, 10))}`
          : ' · not nudged yet'}
      </Text>
      {checklist.map((c) => (
        <Text key={c.key} style={typography.body}>
          {c.done ? '✓' : '○'} {c.label}
          {c.done ? '' : ` — missing (${c.detail})`}
        </Text>
      ))}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={forceNext ? 'Nudge again anyway' : 'Nudge host family'}
        loading={busy} onPress={() => void nudge()} />
      <Button title="Open Sunday" variant="ghost"
        onPress={() => navigation.navigate('ShiftManage',
          { shiftId: item.shift_id })} />
    </Card>
  );
}

type QueueFilter = 'all' | 'ready' | 'waiting' | 'approve' | 'approved';
type QueueItem =
  | { kind: 'ready'; key: string; item: HomeLifecycleItem }
  | { kind: 'waiting'; key: string; item: HomeLifecycleItem }
  | { kind: 'post'; key: string; post: Recognition };

/**
 * The one Ready / Waiting queue: ready-for-post Sundays,
 * waiting-for-pics Sundays and thank-you drafts in a single list
 * with a state filter, instead of three stacked sections reached
 * from three different rows. Each item has one gold action
 * (Posted / Nudge / Approve / Publish); copy, edit, reject and
 * open-Sunday are text links.
 */
export function RecognitionQueueScreen(
  { route }: { route: { params?: { shelterId?: Id; shelterName?: string } } },
) {
  const navigation = useNav();
  const shelterId = route.params?.shelterId;
  // Default to Ready: posting is the queue's main job; Waiting and
  // thank-you drafts are one tap away, not mixed into first view.
  const [filter, setFilter] = useState<QueueFilter>('ready');
  const queue = useAsync(
    () => api.recognitionQueue({ shelter: shelterId }),
    [shelterId]);
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  // The queue runs on GET shifts/queue/ (counts + items, ready
  // first, no date window), not home-summary's windowed lifecycle
  // items, so old waiting Sundays cannot fall out of view.
  const home = useAsync(
    () => api.shiftQueue(slug, shelterId),
    [slug, shelterId]);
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
    caption: i.caption ?? i.post_caption ?? null,
    photos: i.photos ?? [],
  });
  const queueItems = (home.data?.items ?? []).map(toItem);
  const readyItems = queueItems.filter((i) => i.stage === 'ready_for_post');
  const waitingItems = queueItems.filter(
    (i) => i.stage === 'waiting_for_pics');
  const [readyBusy, setReadyBusy] = useState<string | undefined>();
  const [readyNotice, setReadyNotice] = useState<string | undefined>();
  const [readyNames, setReadyNames] = useState<Record<string, string>>({});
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
  const items: QueueItem[] = [
    ...readyItems.map((item) => ({ kind: 'ready' as const, key: `ready-${item.shift_id}`, item })),
    ...waitingItems.map((item) => ({ kind: 'waiting' as const, key: `waiting-${item.shift_id}`, item })),
    ...posts.filter((p) => p.status === 'draft' || p.status === 'rejected')
      .map((post) => ({ kind: 'post' as const, key: `post-${post.id}`, post })),
    ...posts.filter((p) => p.status === 'approved')
      .map((post) => ({ kind: 'post' as const, key: `post-${post.id}`, post })),
    ...posts.filter((p) => !['draft', 'rejected', 'approved'].includes(p.status ?? ''))
      .map((post) => ({ kind: 'post' as const, key: `post-${post.id}`, post })),
  ];
  const visible = items.filter((entry) => {
    if (filter === 'all') return true;
    if (filter === 'ready') return entry.kind === 'ready';
    if (filter === 'waiting') return entry.kind === 'waiting';
    if (filter === 'approve') return entry.kind === 'post'
      && (entry.post.status === 'draft' || entry.post.status === 'rejected');
    return entry.kind === 'post' && entry.post.status === 'approved';
  });
  const counts = {
    ready: readyItems.length, waiting: waitingItems.length,
    approve: posts.filter((p) => p.status === 'draft' || p.status === 'rejected').length,
    approved: posts.filter((p) => p.status === 'approved').length,
  };
  const loading = queue.loading || home.loading;
  const error = queue.error ?? home.error;

  const readyCard = (item: HomeLifecycleItem) => (
    <Card key={item.shift_id}>
      <Text style={typography.heading}>
        Ready · {item.shelter_name} · {formatDate(item.date)}
      </Text>
      <Text style={typography.small}>
        Host: {displayName(item.family_name, 'host family')} ·{' '}
        {item.photo_count} pic{item.photo_count === 1 ? '' : 's'}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {item.photos.slice(0, 6).map((uri) => (
          <Image key={uri} source={{ uri }}
            style={{ width: 96, height: 96, borderRadius: 12 }}
            accessibilityLabel="Service photo" />
        ))}
      </View>
      {item.needs_family_name ? (<>
        <Notice message="Host family name is still a placeholder. Add the real name before posting." tone="error" />
        <TextField label="Host family name"
          value={readyNames[item.shift_id] ?? ''}
          onChangeText={(v) => setReadyNames(
            (m) => ({ ...m, [item.shift_id]: v }))}
          placeholder="e.g. Sharma family" />
      </>) : null}
      <Text selectable style={typography.body}>{item.caption ?? ''}</Text>
      <TextLink title="Copy / share caption first"
        onPress={() => void Share.share({ message: item.caption ?? '' })} />
      <Button title="Posted — mark completed"
        loading={readyBusy === item.shift_id}
        onPress={() => void (async () => {
          setReadyBusy(item.shift_id);
          try {
            await api.confirmSundayPosted(item.shift_id, readyNames[item.shift_id]);
            setReadyNotice('Marked completed. Thank you!');
            await home.reload();
          } catch (e) {
            setReadyNotice(errText(e, 'Could not mark posted.'));
          } finally { setReadyBusy(undefined); }
        })()} />
    </Card>
  );

  return (
    <Screen>
      <Text style={typography.title}>Ready / waiting queue</Text>
      <Text style={typography.body}>
        {route.params?.shelterName ? `${route.params.shelterName} · ` : ''}
        One queue: copy ready captions and mark posted, nudge
        waiting-for-pics hosts, approve thank-you drafts. Posts
        publish only after approval, and then only when the account
        is enabled, live, and credentialed. Preview mode logs only.
      </Text>
      <FilterRow value={filter} onChange={setFilter} options={[
        ['all', `All (${items.length})`],
        ['ready', `Ready (${counts.ready})`],
        ['waiting', `Waiting (${counts.waiting})`],
        ['approve', `To approve (${counts.approve})`],
        ['approved', `Approved (${counts.approved})`],
      ]} />
      {readyNotice ? <Notice message={readyNotice} tone="success" /> : null}
      {loading ? <Loading />
        : error ? <ErrorState message={error}
            onRetry={() => { void queue.reload(); void home.reload(); }} />
        : visible.length === 0
          ? <EmptyState
              title={filter === 'ready' ? 'Nothing ready to post'
                : filter === 'waiting' ? 'Nobody waiting for pics'
                : filter === 'approve' ? 'No drafts to approve'
                : filter === 'approved' ? 'No approved posts yet'
                : 'Queue is clear'}
              message={counts.waiting || counts.approve
                ? `${counts.waiting} waiting for pics · ${counts.approve} draft(s) to approve — switch tabs above.`
                : 'Nothing ready, waiting, or to approve here. Next: check Sundays that need a family.'}
              actionTitle={counts.waiting ? 'See waiting for pics'
                : counts.approve ? 'See drafts to approve'
                : 'See Sundays that need action'}
              onAction={() => (counts.waiting ? setFilter('waiting')
                : counts.approve ? setFilter('approve')
                : navigation.navigate('Tabs',
                  { screen: 'Shifts', params: { filter: 'needs' } }))} />
          : (<>
              {([
                ['ready', `Ready to post (${counts.ready})`],
                ['waiting', `Waiting for pics (${counts.waiting})`],
                ['approve', `Thank-you drafts to approve (${counts.approve})`],
                ['approved', `Approved (${counts.approved})`],
                ['all', 'Other posts'],
              ] as [QueueFilter, string][]).map(([section, label]) => {
                const rows = visible.filter((entry) => section === 'ready'
                  ? entry.kind === 'ready'
                  : section === 'waiting' ? entry.kind === 'waiting'
                  : section === 'approve' ? entry.kind === 'post'
                    && (entry.post.status === 'draft'
                      || entry.post.status === 'rejected')
                  : section === 'approved' ? entry.kind === 'post'
                    && entry.post.status === 'approved'
                  : entry.kind === 'post'
                    && !['draft', 'rejected', 'approved']
                      .includes(entry.post.status ?? ''));
                if (!rows.length) return null;
                return (
                  <View key={section} style={{ gap: 12 }}>
                    {filter === 'all'
                      ? <Text style={typography.heading}>{label}</Text>
                      : null}
                    {rows.map((entry) => entry.kind === 'ready'
                      ? readyCard(entry.item)
                      : entry.kind === 'waiting'
                        ? <WaitingForPicsCard key={entry.key} item={entry.item}
                            onDone={async () => { await home.reload(); }} />
                        : <RecognitionCard key={entry.key} post={entry.post}
                            onDone={queue.reload} />)}
                  </View>
                );
              })}
            </>)}
      <TextLink title="Refresh queue"
        onPress={() => { void queue.reload(); void home.reload(); }} />
    </Screen>
  );
}
