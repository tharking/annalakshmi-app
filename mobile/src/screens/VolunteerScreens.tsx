import React, { useEffect, useState } from 'react';
import { Image, Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as ImagePicker from 'expo-image-picker';
import { api } from '../api/client';
import type { Id, InviteMenuItem, Offer, Replacement, Shift, ShiftRole } from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, RecipeDetails, Screen, TextField, ToggleRow,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO, looksLikePhone } from '../utils/format';
import {
  isPlaceholderFamilyName, isPlaceholderPersonName,
} from '../utils/displayName';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);
const ROLE_LABEL: Record<ShiftRole, string> = {
  cook: 'Cook', delivery: 'Deliver', cook_delivery: 'Cook and deliver',
};
const roleLabel = (role?: string | null) => (
  role && role in ROLE_LABEL ? ROLE_LABEL[role as ShiftRole] : '');
const STATUS_LABELS: Record<string, string> = {
  open: 'Needs a family', pending: 'Waiting', approved: 'Confirmed',
  rejected: 'Not this time', accepted: 'Confirmed', declined: 'Declined',
  claimed: 'Substitute found', confirmed: 'Confirmed', cancelled: 'Cancelled',
  completed: 'Done', active: 'Active member', waiting: 'Waiting',
  offered: 'Waiting for your reply', expired: 'Expired', none: 'No level yet',
  withdrawn: 'Withdrawn',
};
const statusLabel = (status?: string | null) => (
  status ? (STATUS_LABELS[status]
    ?? status.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())) : '');
const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
/** Same rule as Home: past Sundays, and today once the service start
 * time has passed, are no longer open to ask for. */
const stillOpenToAsk = (date?: string, startTime?: string) => {
  if (!date) return true;
  const today = localTodayISO();
  if (date > today) return true;
  if (date < today) return false;
  if (!startTime) return true;
  const [h, m] = startTime.split(':').map(Number);
  const start = new Date(); start.setHours(h || 0, m || 0, 0, 0);
  return Date.now() < start.getTime();
};
const monthLabel = (ym: string) => {
  const [y, m] = ym.split('-').map(Number);
  return new Date(y, (m || 1) - 1, 1)
    .toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
};
/** Copy text on web (Share is unsupported there); true when copied. */
async function copyText(text: string): Promise<boolean> {
  const nav = (globalThis as {
    navigator?: { clipboard?: { writeText: (t: string) => Promise<void> } };
  }).navigator;
  try {
    if (nav?.clipboard?.writeText) { await nav.clipboard.writeText(text); return true; }
  } catch { /* fall through */ }
  try {
    const doc = (globalThis as { document?: Document }).document;
    if (!doc) return false;
    const ta = doc.createElement('textarea');
    ta.value = text; doc.body.appendChild(ta); ta.select();
    const ok = doc.execCommand('copy'); ta.remove(); return ok;
  } catch { return false; }
}
/** Share, with a copy-text fallback where Share is unsupported (web). */
async function shareOrCopy(text: string): Promise<'shared' | 'copied' | 'failed'> {
  try {
    await Share.share({ message: text });
    return 'shared';
  } catch {
    return (await copyText(text)) ? 'copied' : 'failed';
  }
}

/** Volunteer: open Sundays in the selected group, grouped by Sunday
 * with shelter + month filters and one action per Sunday. Asking
 * creates a waiting ask; the organizer confirms. */
export function OpenShiftsScreen() {
  const navigation = useNav();
  const { currentProgram, isVolunteer } = useAuth();
  const slug = currentProgram?.slug;
  const shifts = useAsync(() => api.shifts(slug), [slug]);
  const applications = useAsync(() => api.myApplications());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [noticeByShift, setNoticeByShift] = useState<Record<string, string>>({});
  const [errorByShift, setErrorByShift] = useState<Record<string, string>>({});
  const [choiceByShift, setChoiceByShift] = useState<Record<string, ShiftRole>>({});
  const [shelterFilter, setShelterFilter] = useState<string>('all');
  const [monthFilter, setMonthFilter] = useState<string>('all');

  const apply = async (shift: Shift, role: ShiftRole) => {
    setBusyId(String(shift.id));
    setErrorByShift((m) => ({ ...m, [String(shift.id)]: '' }));
    try {
      await api.applyForShift(shift.id, role);
      setNoticeByShift((m) => ({
        ...m,
        [String(shift.id)]: `Thank you — you asked to ${ROLE_LABEL[role].toLowerCase()} `
          + `on ${formatDate(shift.date)}. The organizer will confirm with you on WhatsApp.`,
      }));
      await applications.reload();
    } catch (e) {
      setErrorByShift((m) => ({
        ...m,
        [String(shift.id)]: errText(e, 'Could not ask for that Sunday.'),
      }));
    } finally { setBusyId(undefined); }
  };

  const open = (shifts.data ?? []).filter((s) =>
    s.status !== 'completed' && s.status !== 'cancelled'
    && stillOpenToAsk(s.date, s.start_time)
    && (!s.cook_family || !s.delivery_family))
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const shelters = [...new Map(open
    .filter((s) => s.shelter?.name)
    .map((s) => [String(s.shelter!.id ?? s.shelter!.name), s.shelter!.name])).entries()];
  const months = [...new Set(open.map((s) => String(s.date ?? '').slice(0, 7))
    .filter((m) => m.length === 7))];
  const visible = open.filter((s) =>
    (shelterFilter === 'all'
      || String(s.shelter?.id ?? s.shelter?.name) === shelterFilter)
    && (monthFilter === 'all' || String(s.date ?? '').startsWith(monthFilter)));
  const bySunday = new Map<string, Shift[]>();
  for (const s of visible) {
    const key = s.date ?? 'date-tbc';
    bySunday.set(key, [...(bySunday.get(key) ?? []), s]);
  }
  const myPending = new Set((applications.data ?? [])
    .filter((a) => a.status === 'pending')
    .map((a) => `${a.shift}:${a.role}`));

  const chipRow = (children: React.ReactNode) => (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>{children}</View>
  );

  return (
    <Screen>
      <Text style={typography.title}>Open Sundays</Text>
      <Text style={typography.body}>
        Sundays at {currentProgram?.brand_name ?? currentProgram?.name ?? 'Annalakshmi'}{' '}
        that still need a family to cook, deliver, or both. Tell us
        &ldquo;we can serve&rdquo; and the organizer will confirm
        with you on WhatsApp.
      </Text>
      <Button title="Sundays we asked for" variant="secondary"
        onPress={() => navigation.navigate('MyApplications')} />
      <Button title="Sundays needing a substitute" variant="secondary"
        onPress={() => navigation.navigate('Replacements')} />
      <Button title="Join a shelter waitlist" variant="ghost"
        onPress={() => navigation.navigate('Waitlist')} />
      {!isVolunteer ? (
        <Notice message="You are not a volunteer family here yet, so you cannot ask for a Sunday. Add your family first." tone="error" />
      ) : null}
      {shelters.length > 1 ? chipRow(
        <>
          <Chip label="All shelters" selected={shelterFilter === 'all'}
            onPress={() => setShelterFilter('all')} />
          {shelters.map(([id, name]) => (
            <Chip key={id} label={name} selected={shelterFilter === id}
              onPress={() => setShelterFilter(id)} />
          ))}
        </>) : null}
      {months.length > 1 ? chipRow(
        <>
          <Chip label="All months" selected={monthFilter === 'all'}
            onPress={() => setMonthFilter('all')} />
          {months.map((m) => (
            <Chip key={m} label={monthLabel(m)} selected={monthFilter === m}
              onPress={() => setMonthFilter(m)} />
          ))}
        </>) : null}
      {shifts.loading ? <Loading />
        : shifts.error ? <ErrorState message={shifts.error} onRetry={shifts.reload} />
        : visible.length === 0
          ? <EmptyState title="No open Sundays right now"
              message="Join a shelter waitlist, see Sundays needing a substitute, or cook together with another family." />
          : [...bySunday.entries()].map(([date, dayShifts]) => (
            <View key={date} style={{ gap: 12 }}>
              <Text style={typography.heading}>{formatDate(date)}</Text>
              {dayShifts.map((s) => {
                const roles: ShiftRole[] = [];
                if (!s.cook_family && !s.delivery_family) roles.push('cook_delivery');
                if (!s.cook_family) roles.push('cook');
                if (!s.delivery_family) roles.push('delivery');
                const choice = choiceByShift[String(s.id)] ?? roles[0];
                const alreadyAsked = choice
                  ? myPending.has(`${s.id}:${choice}`) : false;
                return (
                  <Card key={String(s.id)}>
                    <Text style={typography.heading}>{s.shelter?.name ?? 'Sunday service'}</Text>
                    <Text style={typography.body}>
                      {s.start_time ? `${formatTime(s.start_time)} · ` : ''}
                      {s.meals_needed ? `${s.meals_needed} meals` : ''}
                    </Text>
                    <Text style={typography.small}>
                      Cooking: {s.cook_family?.name ?? 'needs a family'} · Delivering:{' '}
                      {s.delivery_family?.name ?? 'needs a family'}
                    </Text>
                    {roles.length > 1 ? chipRow(roles.map((role) => (
                      <Chip key={role} label={`We can ${ROLE_LABEL[role].toLowerCase()}`}
                        selected={choice === role}
                        onPress={() => setChoiceByShift(
                          (m) => ({ ...m, [String(s.id)]: role }))} />
                    ))) : null}
                    {noticeByShift[String(s.id)]
                      ? <Notice message={noticeByShift[String(s.id)]} tone="success" /> : null}
                    {errorByShift[String(s.id)]
                      ? <Notice message={errorByShift[String(s.id)]} tone="error" /> : null}
                    {alreadyAsked
                      ? <Chip label={`You asked to ${ROLE_LABEL[choice].toLowerCase()} — waiting for the organizer`} selected />
                      : (
                        <Button
                          title={!isVolunteer ? 'Join as a volunteer to serve'
                            : choice
                            ? `We can ${ROLE_LABEL[choice].toLowerCase()} this Sunday`
                            : 'Choose cook or deliver above'}
                          disabled={!isVolunteer || !choice}
                          loading={busyId === String(s.id)}
                          onPress={() => choice && void apply(s, choice)} />
                      )}
                  </Card>
                );
              })}
            </View>
          ))}
    </Screen>
  );
}

export function MyApplicationsScreen() {
  const applications = useAsync(() => api.myApplications());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const withdraw = async (id: Id, label: string) => {
    const ok = await confirmAction('Withdraw this ask?',
      `Your family will no longer be asking for ${label}. You can ask for another Sunday any time.`,
      'Withdraw');
    if (!ok) return;
    setBusyId(String(id)); setError(undefined); setNotice(undefined);
    try {
      await api.withdrawApplication(id);
      setNotice(`Withdrawn: ${label}.`);
      await applications.reload();
    } catch (e) { setError(errText(e, 'Could not withdraw that ask.')); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Sundays we asked for</Text>
      <Text style={typography.small}>
        Sundays you asked for wait for the organizer to confirm.
        You will also hear on WhatsApp. Changed your mind? Withdraw
        a waiting ask below.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {applications.loading ? <Loading />
        : applications.error
          ? <ErrorState message={applications.error} onRetry={applications.reload} />
          : (applications.data ?? []).length === 0
            ? <EmptyState title="No Sundays asked for yet"
                message="Ask for an open Sunday and it will show here." />
            : (applications.data ?? []).map((a) => (
              <Card key={String(a.id)}>
                <Text style={typography.body}>
                  {a.shelter_name ?? 'Shelter'} · {formatDate(a.shift_date)}
                </Text>
                <Text style={typography.small}>
                  {roleLabel(a.role)}
                  {a.rejection_reason ? ` · ${a.rejection_reason}` : ''}
                </Text>
                <Chip label={statusLabel(a.status)} selected={a.status === 'approved'} />
                {a.status === 'pending' ? (
                  <Button title="Withdraw this ask" variant="ghost"
                    loading={busyId === String(a.id)}
                    onPress={() => void withdraw(a.id,
                      `${a.shelter_name ?? 'Shelter'} · ${formatDate(a.shift_date)}`)} />
                ) : null}
              </Card>))}
    </Screen>
  );
}

/** Sundays needing a substitute: offer to take one; confirm or
 * decline a substitute for my Sunday; organizers can confirm too. */
export function ReplacementsScreen() {
  const { currentProgram, isVolunteer, isSupervisor, coordinatorShelterIds } = useAuth();
  const slug = currentProgram?.slug;
  const open = useAsync(() => api.replacements(slug, 'open'), [slug]);
  const claimed = useAsync(() => api.replacements(slug, 'claimed'), [slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (id: Id, fn: () => Promise<unknown>, done: string) => {
    setBusyId(String(id)); setError(undefined); setNotice(undefined);
    try {
      await fn();
      setNotice(done);
      await open.reload(); await claimed.reload();
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };
  const canConfirm = (r: Replacement) => Boolean(r.is_mine || isSupervisor
    || (r.shelter?.id && coordinatorShelterIds.includes(String(r.shelter.id))));

  const card = (r: Replacement) => (
    <Card key={String(r.id)}>
      <Text style={typography.heading}>{r.shelter?.name ?? 'Sunday service'}</Text>
      <Text style={typography.body}>
        {formatDate(r.shift_date)}
        {r.meals_needed ? ` · ${r.meals_needed} meals` : ''}
        {r.role ? ` · ${roleLabel(r.role)}` : ''}
      </Text>
      <Text style={typography.small}>
        {r.requested_by_family?.name ?? 'A family'} needs a substitute
        {r.claimed_by_family ? ` · ${r.claimed_by_family.name} can take it` : ''}
        {r.is_mine ? ' · your Sunday' : ''}
      </Text>
      {r.note ? <Text style={typography.small}>“{r.note}”</Text> : null}
      <Chip label={statusLabel(r.status)} selected={r.status === 'claimed'} />
      {r.status === 'open' && !r.is_mine && isVolunteer ? (
        <Button title="We can take this Sunday" loading={busyId === String(r.id)}
          onPress={async () => {
            const ok = await confirmAction('Take this Sunday?',
              `Your family would serve on ${formatDate(r.shift_date)}${r.shelter?.name ? ` at ${r.shelter.name}` : ''}. The other family keeps it until the swap is confirmed.`,
              'We can take it');
            if (ok) void act(r.id, () => api.claimReplacement(r.id),
              'Thank you. The other family (or the organizer) confirms the swap; they keep the Sunday until then.');
          }} />
      ) : null}
      {r.status === 'claimed' && canConfirm(r) ? (
        <>
          <Button title="Confirm substitute" loading={busyId === String(r.id)}
            onPress={async () => {
              const ok = await confirmAction('Confirm this substitute?',
                'This Sunday moves to the substitute family.', 'Confirm substitute');
              if (ok) void act(r.id, () => api.confirmReplacement(r.id),
                'Substitute confirmed. This Sunday has moved to the new family.');
            }} />
          <Button title="Decline substitute" variant="danger"
            disabled={busyId === String(r.id)}
            onPress={async () => {
              const ok = await confirmAction('Decline this substitute?',
                'We will keep looking for another family for this Sunday.', 'Decline');
              if (ok) void act(r.id, () => api.declineReplacementClaim(r.id),
                'Declined. We are still looking for a substitute.');
            }} />
        </>
      ) : null}
      {r.is_mine && r.status !== 'confirmed' ? (
        <Button title="Cancel — we can serve after all" variant="ghost"
          disabled={busyId === String(r.id)}
          onPress={async () => {
            const ok = await confirmAction('Cancel looking for a substitute?',
              'Your family keeps this Sunday.', 'Keep our Sunday');
            if (ok) void act(r.id, () => api.cancelReplacement(r.id),
              'Cancelled. Your family keeps this Sunday.');
          }} />
      ) : null}
    </Card>
  );

  return (
    <Screen>
      <Text style={typography.title}>Sundays needing a substitute</Text>
      <Text style={typography.body}>
        A family who needs a substitute keeps the Sunday until another
        family confirms, so no Sunday is left without food. The first
        family to offer takes it.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Text style={typography.heading}>Needs a family</Text>
      {open.loading ? <Loading />
        : open.error ? <ErrorState message={open.error} onRetry={open.reload} />
        : (open.data ?? []).length === 0
          ? <EmptyState title="No Sunday needs a substitute" />
          : (open.data ?? []).map(card)}
      <Text style={typography.heading}>Substitute found, waiting to confirm</Text>
      {claimed.loading ? <Loading />
        : claimed.error ? <ErrorState message={claimed.error} onRetry={claimed.reload} />
        : (claimed.data ?? []).length === 0
          ? <EmptyState title="Nothing waiting to confirm" />
          : (claimed.data ?? []).map(card)}
    </Screen>
  );
}

/** Volunteer: join/leave shelters in the selected program. Joined
 * state comes from GET /me/shelter-mappings/ (server truth, left
 * shelters included with joined=false), refreshed after every
 * join/leave. */
export function MySheltersScreen() {
  const { currentProgram, isVolunteer } = useAuth();
  const slug = currentProgram?.slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const mappings = useAsync(
    () => (slug ? api.myShelterMappings(slug) : Promise.resolve([])), [slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const byShelter = new Map(
    (mappings.data ?? []).map((m) => [String(m.shelter_id), m]));
  const toggle = async (shelterId: Id, name: string, join: boolean) => {
    setBusyId(String(shelterId)); setError(undefined); setNotice(undefined);
    try {
      if (join) await api.joinShelter(shelterId);
      else await api.leaveShelter(shelterId);
      await mappings.reload();
      setNotice(join
        ? `Joined ${name}. Sundays there can now be offered to your family.`
        : `Left ${name}. You can rejoin any time.`);
    } catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusyId(undefined); }
  };

  return (
    <Screen>
      <Text style={typography.title}>My shelters</Text>
      <Text style={typography.body}>
        Join the shelters your family wants to serve at with{' '}
        {currentProgram?.brand_name ?? currentProgram?.name ?? 'Annalakshmi'}.
      </Text>
      {!isVolunteer ? (
        <Notice message="Add your family as volunteers before picking shelters." tone="error" />
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {shelters.loading || mappings.loading ? <Loading />
        : shelters.error ? <ErrorState message={shelters.error} onRetry={shelters.reload} />
        : mappings.error ? <ErrorState message={mappings.error} onRetry={mappings.reload} />
        : (shelters.data ?? []).length === 0
          ? <EmptyState title="No shelters yet" />
          : (shelters.data ?? []).map((s) => {
            const mapping = byShelter.get(String(s.id));
            const isJoined = Boolean(mapping?.joined ?? mapping?.is_active);
            return (
              <Card key={String(s.id)}>
                <Text style={typography.heading}>{s.name}</Text>
                <Text style={typography.small}>
                  {[s.city, s.area].filter(Boolean).join(' · ')}
                  {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
                </Text>
                {isJoined ? <Chip label="Joined" selected /> : null}
                {isJoined && mapping?.preferred
                  ? <Chip label="Ask us first" selected /> : null}
                <Button
                  title={isJoined ? `Leave ${s.name}` : `Join ${s.name}`}
                  variant={isJoined ? 'danger' : 'primary'}
                  disabled={!isVolunteer}
                  loading={busyId === String(s.id)}
                  onPress={async () => {
                    if (isJoined) {
                      const ok = await confirmAction(`Leave ${s.name}?`,
                        'Sundays there will no longer be offered to your family. You can rejoin any time.',
                        'Leave shelter');
                      if (!ok) return;
                    }
                    void toggle(s.id, s.name, !isJoined);
                  }} />
              </Card>
            );
          })}
    </Screen>
  );
}

/** Host invite card + families who asked to join + photo entry.
 * Host families see the asks first and never guest UI on their own
 * cook-together; organizers can create the no-app host link here. */
export function PartyDetailScreen(
  { route }: { route: { params: { partyId: Id } } },
) {
  const navigation = useNav();
  const { isVolunteer, isSupervisor, isCoordinator } = useAuth();
  const partyId = route.params.partyId;
  const party = useAsync(() => api.party(partyId), [partyId]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await party.reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };

  if (party.loading) return <Screen><Loading /></Screen>;
  if (party.error || !party.data) {
    return <Screen><ErrorState message={party.error ?? 'Cook-together not found.'}
      onRetry={party.reload} /></Screen>;
  }
  const p = party.data;
  const card = p.invite_card;
  const isHost = Boolean(card?.is_host);
  const menu: InviteMenuItem[] = card?.menu ?? (p.menu_items ?? []);
  const joinRequests = p.join_requests ?? [];
  const spotsLeft = card?.spots_left
    ?? (p.capacity_guests !== undefined
      ? Math.max(0, p.capacity_guests - (p.accepted_guest_count ?? 0))
      : undefined);

  const inviteText = () => [
    `Cook together with us — ${p.title ?? 'Annalakshmi'}`,
    `${formatDate(card?.date ?? p.date)}${(card?.start_time ?? p.start_time) ? ` · ${formatTime(card?.start_time ?? p.start_time)}` : ''}`,
    card?.shelter ? `Serving ${card.shelter.name}${card.shelter.city ? `, ${card.shelter.city}` : ''}` : '',
    (card?.area ?? p.area) ? `Area: ${card?.area ?? p.area}` : '',
    `Host family: ${p.host_family?.name ?? card?.host_family?.name ?? 'host family'}`,
    menu.length
      ? `Menu: ${menu.map((m) => `${m.name ?? 'item'}${m.batches_needed ? ` × ${m.batches_needed} ${plural(m.batches_needed, 'batch', 'batches')}` : ''}`).join(', ')}`
      : '',
    card?.meals_needed ? `${card.meals_needed} meals` : '',
    spotsLeft !== undefined
      ? `${spotsLeft} ${plural(spotsLeft, 'guest spot', 'guest spots')} open` : '',
    // Address only when the API sent it to us (host/accepted/organizer).
    p.address ? `Address: ${p.address}`
      : 'Address shared after the host family accepts you.',
  ].filter(Boolean).join('\n');

  const shareInvite = async () => {
    setError(undefined); setNotice(undefined);
    const result = await shareOrCopy(inviteText());
    if (result === 'copied') setNotice('Invite copied — paste it anywhere to share.');
    else if (result === 'failed') {
      setError('Sharing is not available here and copying failed. Long-press the invite text to copy it manually.');
    }
  };
  const copyInvite = async () => {
    setError(undefined);
    if (await copyText(inviteText())) {
      setNotice('Invite copied — paste it anywhere to share.');
    } else {
      setError('Copying is not available here. Use Share invite instead.');
    }
  };

  const joinAsks = (isHost || isSupervisor || isCoordinator) ? (
    <>
      <Text style={typography.heading}>Families who asked to join</Text>
      {joinRequests.length === 0
        ? <EmptyState title="No family has asked to join yet" />
        : joinRequests.map((j) => (
          <Card key={String(j.id)}>
            <Text style={typography.body}>{j.family?.name ?? 'Family'}</Text>
            <Text style={typography.small}>
              {j.guest_count
                ? `${j.guest_count} ${plural(j.guest_count, 'guest', 'guests')} · ` : ''}
              {statusLabel(j.status)}
            </Text>
            {j.message ? <Text style={typography.small}>“{j.message}”</Text> : null}
            {j.status === 'pending' && isHost ? (
              <>
                <Button title="Accept (shares your address)" loading={busy}
                  onPress={async () => {
                    const ok = await confirmAction('Accept this family?',
                      `Your home address will be shared with ${j.family?.name ?? 'this family'}.`,
                      'Accept and share address');
                    if (ok) void act(async () => {
                      const r = await api.acceptJoinRequest(j.id);
                      return r.detail ?? 'Accepted. Your address is now shared with them.';
                    });
                  }} />
                <Button title="Decline" variant="danger" disabled={busy}
                  onPress={async () => {
                    const ok = await confirmAction('Decline this family?',
                      'They will not be able to join this cook-together.',
                      'Decline');
                    if (ok) void act(async () => {
                      const r = await api.declineJoinRequest(j.id);
                      return r.detail ?? 'Declined.';
                    });
                  }} />
              </>
            ) : null}
          </Card>))}
      {!isHost ? (
        <Card>
          <Text style={typography.heading}>Link for a host family without the app</Text>
          <Text style={typography.small}>
            A host family without an account can manage this cook-together
            from a secure WhatsApp link — no app or signup needed. Create a
            fresh link to share with them.
          </Text>
          <Button title="Create host family link" variant="secondary"
            loading={busy}
            onPress={() => void act(async () => {
              const link = await api.createPartyActionLink(partyId);
              if (link.url) {
                const result = await shareOrCopy(
                  `Your cook-together link (no account needed): ${link.url}`);
                return result === 'copied'
                  ? 'Link created and copied — paste it to the host family. It expires after the service date.'
                  : 'Link created and shared. It expires after the service date and can be revoked.';
              }
              return 'Link created, but the server did not return a link.';
            })} />
        </Card>
      ) : null}
    </>
  ) : null;

  return (
    <Screen>
      <Text style={typography.title}>{p.title ?? 'Cook together'}</Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {isHost ? joinAsks : null}
      <Card>
        <Text style={typography.heading}>Invite card</Text>
        <Text style={typography.body}>
          {formatDate(card?.date ?? p.date)}
          {(card?.start_time ?? p.start_time)
            ? ` · ${formatTime(card?.start_time ?? p.start_time)}` : ''}
        </Text>
        {card?.shelter
          ? <Text style={typography.body}>Serving {card.shelter.name}
              {card.shelter.city ? `, ${card.shelter.city}` : ''}</Text> : null}
        {(card?.area ?? p.area) || (card?.city ?? p.city)
          ? <Text style={typography.body}>
              Area: {[card?.area ?? p.area, card?.city ?? p.city]
                .filter(Boolean).join(', ')}
            </Text> : null}
        <Text style={typography.body}>
          Host family: {p.host_family?.name ?? card?.host_family?.name ?? 'host family'}
          {isHost ? ' (you)' : ''}
        </Text>
        {card?.meals_needed
          ? <Text style={typography.body}>{card.meals_needed} meals needed</Text> : null}
        {spotsLeft !== undefined
          ? <Text style={typography.small}>
              {spotsLeft} {plural(spotsLeft, 'guest spot', 'guest spots')} open
            </Text> : null}
        {p.address
          ? <Text style={typography.body}>Address: {p.address}</Text>
          : <Text style={typography.small}>
              Address is shared only after the host family accepts you.
            </Text>}
        {p.notes ? <Text style={typography.small}>{p.notes}</Text> : null}
        <Button title="Share invite" variant="secondary"
          onPress={() => void shareInvite()} />
        <Button title="Copy invite text" variant="ghost"
          onPress={() => void copyInvite()} />
      </Card>
      {!isHost && isVolunteer ? (
        p.my_join_status
          ? <Chip label={`You asked to join: ${statusLabel(p.my_join_status)}`} selected />
          : (
            <Button title="Ask to join" loading={busy}
              onPress={() => void act(async () => {
                const result = await api.requestToJoinParty(partyId);
                return result.detail
                  ?? 'Asked to join. The host family replies first; their address is shared only after they accept.';
              })} />
          )
      ) : null}
      <Text style={typography.heading}>Menu and quantities</Text>
      {menu.length === 0
        ? <EmptyState title="Menu not chosen yet"
            message={isHost
              ? 'Choose the menu for this Sunday; it will appear here and on the invite.'
              : 'The host family will choose the menu before the Sunday.'} />
        : menu.map((m) => (
          <Card key={String(m.id)}>
            <Text style={typography.body}>{m.name ?? 'Menu item'}</Text>
            <RecipeDetails item={m} meals={m.quantity_for_meals} />
          </Card>))}
      {isHost && p.shift ? (
        <Button title={menu.length ? 'Change menu' : 'Choose menu'}
          variant="secondary"
          onPress={() => navigation.navigate('MenuPartyCard',
            { shiftId: p.shift! })} />
      ) : null}
      {!isHost ? joinAsks : null}
      <Button title="Upload cook-together photos" variant="secondary"
        onPress={() => navigation.navigate('PhotoUpload',
          { partyId, shiftId: p.shift ?? undefined })} />
    </Screen>
  );
}

/** Photo upload from device (consent required, server-enforced). */
export function PhotoUploadScreen(
  { route }: { route: { params?: { partyId?: Id; shiftId?: Id } } },
) {
  const { partyId, shiftId } = route.params ?? {};
  const [asset, setAsset] = useState<ImagePicker.ImagePickerAsset | undefined>();
  const [caption, setCaption] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const photos = useAsync(
    () => (partyId ? api.photos({ party: partyId }) : Promise.resolve([])),
    [partyId]);

  const pick = async () => {
    setError(undefined);
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) {
      setError('Photo library permission is needed to pick a picture.');
      return;
    }
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images'], quality: 0.85,
    });
    if (!result.canceled && result.assets?.[0]) setAsset(result.assets[0]);
  };
  const upload = async () => {
    if (!asset) { setError('Pick a picture first.'); return; }
    if (!consent) {
      setError('Confirm everyone pictured consented to sharing.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const form = new FormData();
      const name = asset.fileName ?? `photo-${Date.now()}.jpg`;
      // Web: image-picker assets carry a real File; the RN
      // {uri,name,type} shape only works on native.
      const webFile = (asset as { file?: Blob }).file;
      if (webFile) {
        form.append('image', webFile, name);
      } else if (asset.uri.startsWith('blob:') || asset.uri.startsWith('data:')) {
        form.append('image', await (await fetch(asset.uri)).blob(), name);
      } else {
        form.append('image', {
          uri: asset.uri, name, type: asset.mimeType ?? 'image/jpeg',
        } as unknown as Blob);
      }
      if (partyId) form.append('party', String(partyId));
      if (shiftId) form.append('shift', String(shiftId));
      if (caption.trim()) form.append('caption', caption.trim());
      form.append('consent_confirmed', 'true');
      await api.uploadPhoto(form);
      setNotice('Photo uploaded. Thank you for serving.');
      setAsset(undefined); setCaption(''); setConsent(false);
      await photos.reload();
    } catch (e) { setError(errText(e, 'Upload failed. The photo was not saved.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Upload photos</Text>
      <Text style={typography.body}>
        Cook-together and delivery photos help thank-you posts. Only
        upload pictures where everyone pictured agreed to sharing.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title={asset ? 'Pick a different picture' : 'Pick a picture'}
        variant="secondary" onPress={pick} />
      {asset ? (
        <Image source={{ uri: asset.uri }}
          style={{ width: '100%', height: 240, borderRadius: 14 }}
          resizeMode="cover" accessibilityLabel="Selected photo preview" />
      ) : null}
      <TextField label="Caption (optional)" value={caption}
        onChangeText={setCaption} />
      <ToggleRow label="Everyone pictured consented to sharing"
        value={consent} onChange={setConsent}
        description="Required. Children under 18 are never shown publicly." />
      <Button title="Upload photo" onPress={upload} loading={busy} />
      {partyId ? (
        <>
          <Text style={typography.heading}>Cook-together photos</Text>
          {photos.loading ? <Loading />
            : photos.error ? <ErrorState message={photos.error} onRetry={photos.reload} />
            : (photos.data ?? []).length === 0
              ? <EmptyState title="No photos yet" />
              : (photos.data ?? []).map((photo) => (
                <Card key={String(photo.id)}>
                  {photo.image || photo.image_url ? (
                    <Image source={{ uri: photo.image ?? photo.image_url }}
                      style={{ width: '100%', height: 200, borderRadius: 12 }}
                      resizeMode="cover" />
                  ) : null}
                  {photo.caption
                    ? <Text style={typography.small}>{photo.caption}</Text> : null}
                </Card>))}
        </>
      ) : null}
    </Screen>
  );
}

/**
 * Full service history, grouped by group (GET /me/history/).
 * Raw API values (status, joined-via, tier) go through labels.
 */
export function MyHistoryScreen() {
  const history = useAsync(() => api.myHistory());
  const data = history.data;
  const totals = data?.totals;
  const offerCard = (o: Offer) => (
    <Card key={String(o.id)}>
      <Text style={typography.body}>
        {formatDate(o.shift?.date)}
        {o.shift?.shelter?.name ? ` · ${o.shift.shelter.name}` : ''}
      </Text>
      <Text style={typography.small}>
        {[roleLabel(o.role), statusLabel(o.status)].filter(Boolean).join(' · ')}
      </Text>
    </Card>
  );
  return (
    <Screen>
      <Text style={typography.title}>My service history</Text>
      <Text style={typography.body}>
        Your family&apos;s Sundays and thank-you level, including service
        from before you signed in with your phone number.
      </Text>
      {history.loading ? <Loading />
        : history.error ? <ErrorState message={history.error} onRetry={history.reload} />
        : !data || data.programs.length === 0
          ? <EmptyState title="No history yet"
              message="Join Annalakshmi as a volunteer family and your Sundays will appear here." />
          : (
            <>
              {totals ? (
                <Card>
                  <Text style={typography.heading}>All together</Text>
                  <Text style={typography.body}>
                    {totals.upcoming} upcoming · {totals.past} past ·{' '}
                    {totals.service_records}{' '}
                    {plural(totals.service_records, 'Sunday', 'Sundays')} served ·{' '}
                    {totals.meals_served} meals served ·{' '}
                    {totals.services_last_12m}{' '}
                    {plural(totals.services_last_12m, 'Sunday', 'Sundays')} in the last 12 months
                  </Text>
                </Card>
              ) : null}
              {data.programs.map((entry) => (
                <View key={entry.program.slug} style={{ gap: 12 }}>
                  <Text style={typography.heading}>
                    {entry.program.brand_name ?? entry.program.name}
                  </Text>
                  <Text style={typography.small}>
                    {entry.membership_status
                      ? statusLabel(entry.membership_status) : 'History only'}
                    {entry.joined_via && entry.joined_via !== 'seed'
                      ? ` · joined ${entry.joined_via.replace(/_/g, ' ')}` : ''}
                    {entry.award?.tier && entry.award.tier !== 'none'
                      ? ` · ${entry.award.tier.replace(/^./, (c) => c.toUpperCase())} thank-you level (${entry.award.services_last_12m ?? 0} ${plural(entry.award.services_last_12m ?? 0, 'Sunday', 'Sundays')} in 12 months)`
                      : ''}
                  </Text>
                  <Text style={typography.body}>Upcoming</Text>
                  {entry.upcoming_shifts.length === 0
                    ? <Text style={typography.small}>No upcoming Sundays.</Text>
                    : entry.upcoming_shifts.map(offerCard)}
                  <Text style={typography.body}>Past</Text>
                  {entry.past_shifts.length === 0
                    ? <Text style={typography.small}>No past Sundays.</Text>
                    : entry.past_shifts.map(offerCard)}
                  {entry.service_records.length ? (
                    <>
                      <Text style={typography.body}>Sundays served</Text>
                      {entry.service_records.map((r) => (
                        <Card key={String(r.id)}>
                          <Text style={typography.body}>
                            {formatDate(r.service_date)}
                            {r.kind ? ` · ${statusLabel(r.kind)}` : ''}
                            {r.meals_served ? ` · ${r.meals_served} meals` : ''}
                          </Text>
                        </Card>))}
                    </>
                  ) : null}
                </View>
              ))}
            </>
          )}
    </Screen>
  );
}

/**
 * Phone-number change verified by a WhatsApp code to the new number.
 * Old cook-together links stop working when the number changes.
 * POST /me/phone-change/request|verify/ (code to the new number).
 */
export function PhoneChangeScreen() {
  const { user, refreshSession, currentProgram } = useAuth();
  const [newPhone, setNewPhone] = useState('');
  const [code, setCode] = useState('');
  const [codeSent, setCodeSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const request = async () => {
    if (!looksLikePhone(newPhone)) {
      setError('Enter the new mobile number with country code.');
      return;
    }
    if (newPhone.trim() === user?.phone) {
      setError('That is already your number.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.requestPhoneChange(newPhone.trim(), currentProgram?.slug);
      setCodeSent(true);
      const shownCode = result.staging_demo_code ?? result.dev_code;
      if (shownCode) setCode(shownCode);
      setNotice(shownCode
        ? 'Staging only: no WhatsApp message was sent. The code is filled in below — tap Verify to confirm the change.'
        : (result.detail
          ?? `A WhatsApp code was sent to ${newPhone.trim()}. Enter it to confirm the change.`));
    } catch (e) { setError(errText(e, 'Could not send the code.')); }
    finally { setBusy(false); }
  };
  const verify = async () => {
    if (code.trim().length < 4) { setError('Enter the one-time code.'); return; }
    const ok = await confirmAction('Change your phone number?',
      'Your login and volunteer record move to the new number. Old cook-together links stop working, and future codes go to the new number.',
      'Change number');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.verifyPhoneChange(code.trim(), currentProgram?.slug);
      await refreshSession();
      setNotice((result.detail ?? 'Phone number changed.')
        + (result.revoked_action_links
          ? ` ${result.revoked_action_links} old cook-together ${plural(result.revoked_action_links, 'link', 'links')} stopped working.` : '')
        + ' Sign in with the new number next time.');
      setCodeSent(false); setCode(''); setNewPhone('');
    } catch (e) { setError(errText(e, 'That code did not work. Number unchanged.')); }
    finally { setBusy(false); }
  };

  return (
    <Screen>
      <Text style={typography.title}>Change phone number</Text>
      <Text style={typography.body}>
        Current number: {user?.phone ?? '—'}. We verify the new number
        with a WhatsApp code before moving your account and volunteer
        record. Old cook-together links stop working when the number changes.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <TextField label="New mobile number (WhatsApp)" value={newPhone}
        onChangeText={setNewPhone} keyboardType="phone-pad"
        placeholder="+1 425 555 0123" />
      <Button title={codeSent ? 'Resend code to new number' : 'Send code to new number'}
        variant="secondary" onPress={request} loading={busy} />
      {codeSent ? (
        <>
          <TextField label="One-time code" value={code} onChangeText={setCode}
            keyboardType="number-pad" autoComplete="one-time-code"
            placeholder="123456" />
          <Button title="Verify and change number" onPress={verify} loading={busy} />
        </>
      ) : null}
    </Screen>
  );
}

/**
 * Family profile: family fields, members, and per-member privacy
 * choices (Facebook/Instagram usernames are never collected). Save confirmations
 * render next to the button that was tapped (never off-screen).
 * Children under 18 get no username fields and no tagging choices.
 */
export function FamilyProfileScreen() {
  const navigation = useNav();
  const { currentProgram, refreshSession, user } = useAuth();
  const family = useAsync(() => api.myFamily());
  const [form, setForm] = useState({
    name: '', city: '', area: '', contact_email: '', home_address: '',
  });
  const [yourName, setYourName] = useState('');
  const [memberEdits, setMemberEdits] = useState<Record<string, {
    whatsapp_id: string;
  }>>({});
  const [consentMemberId, setConsentMemberId] = useState<Id | undefined>();
  const [consent, setConsent] = useState({
    contact_sharing: false, social_tagging: false, photo: false, birthday: false,
  });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [ownDetails, setOwnDetails] = useState({
    date_of_birth: '',
  });

  useEffect(() => {
    const f = family.data;
    if (f) {
      setForm({
        // Never prefill the placeholder: prompt for the real name.
        name: isPlaceholderFamilyName(f.name) ? '' : (f.name ?? ''),
        city: f.city ?? '', area: f.area ?? '',
        contact_email: f.contact_email ?? '', home_address: f.home_address ?? '',
      });
      setYourName(isPlaceholderPersonName(user?.name)
        ? '' : (user?.name ?? ''));
      const edits: typeof memberEdits = {};
      for (const m of f.members ?? []) {
        if (m.id) {
          edits[String(m.id)] = {
            whatsapp_id: m.whatsapp_id ?? '',
          };
        }
      }
      setMemberEdits(edits);
      const digits = (v?: string) => (v ?? '').replace(/\D/g, '');
      const own = (f.members ?? []).find(
        (m) => m.phone && digits(m.phone) === digits(user?.phone));
      if (own) {
        setOwnDetails({
          date_of_birth: own.date_of_birth ?? '',
        });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [family.data]);

  const members = family.data?.members ?? [];
  const adultMembers = members.filter((m) => !m.is_minor);
  const consentMember = adultMembers.find(
    (m) => String(m.id) === String(consentMemberId))
    ?? adultMembers.find((m) => m.is_primary) ?? adultMembers[0];
  const digitsOf = (v?: string) => (v ?? '').replace(/\D/g, '');
  const ownMemberId = members.find(
    (m) => m.phone && digitsOf(m.phone) === digitsOf(user?.phone))?.id;

  useEffect(() => {
    if (consentMember) {
      const next = {
        contact_sharing: false, social_tagging: false, photo: false, birthday: false,
      };
      for (const c of consentMember.consents ?? []) {
        if (c.kind in next) next[c.kind as keyof typeof next] = c.granted;
      }
      setConsent(next);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [consentMember?.id, family.data]);

  const [noticeSection, setNoticeSection] = useState<string>('top');
  const act = async (fn: () => Promise<string>, section = 'top') => {
    setBusy(true); setError(undefined); setNotice(undefined);
    setNoticeSection(section);
    try { setNotice(await fn()); await family.reload(); await refreshSession(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  const sectionNotice = (section: string) => (
    noticeSection === section && notice
      ? <Notice message={notice} tone="success" />
      : noticeSection === section && error
        ? <Notice message={error} tone="error" /> : null
  );

  if (family.loading) return <Screen><Loading /></Screen>;
  if (family.error || !family.data) {
    return (
      <Screen>
        <Text style={typography.title}>Family profile</Text>
        <EmptyState title="No family profile yet"
          message="A family profile is only needed to volunteer. Organizers do not need one." />
        <TextField label="Family name" value={form.name}
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))}
          placeholder="e.g. Sharma family" />
        {sectionNotice('register')}
        <Button title="Add our family" loading={busy}
          onPress={() => void act(async () => {
            if (isPlaceholderFamilyName(form.name)) {
              throw new Error('Enter your real family name, so '
                + 'thank-you posts do not say My family.');
            }
            await api.createFamily({
              name: form.name.trim(), program_slug: currentProgram?.slug,
            });
            return 'Family added. Welcome!';
          }, 'register')} />
      </Screen>
    );
  }

  return (
    <Screen>
      <Text style={typography.title}>Family profile</Text>
      <Card>
        <Text style={typography.heading}>Family</Text>
        {family.data.needs_family_name
          || isPlaceholderFamilyName(family.data.name) ? (
            <Notice tone="error"
              message="Add your real family name (for example Sharma family) so thank-you posts do not say My family." />
          ) : null}
        <TextField label="Family name" value={form.name}
          placeholder="e.g. Sharma family"
          onChangeText={(v) => setForm((f) => ({ ...f, name: v }))} />
        <TextField label="Your name" value={yourName}
          placeholder="e.g. Priya Sharma"
          onChangeText={setYourName} />
        <TextField label="City" value={form.city}
          onChangeText={(v) => setForm((f) => ({ ...f, city: v }))} />
        <TextField label="Area" value={form.area}
          onChangeText={(v) => setForm((f) => ({ ...f, area: v }))} />
        <TextField label="Contact email" value={form.contact_email}
          onChangeText={(v) => setForm((f) => ({ ...f, contact_email: v }))}
          keyboardType="email-address" autoCapitalize="none" />
        <TextField label="Home address (for hosting; shared only after you accept a family who asked to join)"
          value={form.home_address}
          onChangeText={(v) => setForm((f) => ({ ...f, home_address: v }))} />
        <Button title="Save family profile" loading={busy}
          onPress={() => void act(async () => {
            if (isPlaceholderFamilyName(form.name)) {
              throw new Error('Enter your real family name, so '
                + 'thank-you posts do not say My family.');
            }
            if (yourName.trim()
              && !isPlaceholderPersonName(yourName)) {
              await api.updateMe({ name: yourName.trim() });
              if (ownMemberId) {
                await api.updateMember(ownMemberId,
                  { name: yourName.trim() });
              }
            }
            await api.updateMyFamily({
              name: form.name.trim(), city: form.city.trim(),
              area: form.area.trim(), contact_email: form.contact_email.trim(),
              home_address: form.home_address.trim(),
            });
            return 'Family profile saved.';
          }, 'family')} />
        {sectionNotice('family')}
      </Card>
      <Text style={typography.heading}>Family members</Text>
      {members.length === 0
        ? <EmptyState title="No members yet" message="Add members so everyone is thanked." />
        : members.map((m) => {
          const edit = memberEdits[String(m.id)] ?? {
            whatsapp_id: '',
          };
          const setEdit = (patch: Partial<typeof edit>) => setMemberEdits(
            (all) => ({ ...all, [String(m.id)]: { ...edit, ...patch } }));
          return (
            <Card key={String(m.id)}>
              <Text style={typography.body}>
                {m.name}{m.is_primary ? ' · main contact' : ''}
                {m.is_minor ? ' · child under 18, kept private' : ''}
              </Text>
              {m.phone ? <Text style={typography.small}>{m.phone}</Text> : null}
              {m.date_of_birth ? (
                <Text style={typography.small}>
                  Date of birth: {m.date_of_birth}
                  {m.date_of_birth_verified ? ' · confirmed' : ' · not confirmed yet'}
                </Text>
              ) : null}
              {(!m.date_of_birth_verified && m.date_of_birth) ? (
                <Text style={typography.small}>
                  Date of birth that is not confirmed yet is not used for
                  birthday wishes until the person
                  confirms their own details.
                </Text>
              ) : null}
              {m.is_minor ? (
                <Text style={typography.small}>
                  Children under 18 are kept private: no usernames, no
                  tagging in thank-you posts, never shown publicly.
                </Text>
              ) : String(m.id) === String(ownMemberId) ? (
                <Text style={typography.small}>
                  Your own details are in &ldquo;Confirm your own
                  details&rdquo; below, so you only enter them once.
                </Text>
              ) : (
                <>
                  <TextField label="WhatsApp number (optional)" value={edit.whatsapp_id}
                    onChangeText={(v) => setEdit({ whatsapp_id: v })}
                    autoCapitalize="none" />
                  <Button title={`Save ${m.name}'s WhatsApp number`} variant="secondary"
                    loading={busy}
                    onPress={() => m.id && void act(async () => {
                      await api.updateMember(m.id!, edit);
                      return `${m.name}'s WhatsApp number saved.`;
                    }, `member:${m.id}`)} />
                  {sectionNotice(`member:${m.id}`)}
                </>
              )}
            </Card>
          );
        })}
      {(() => {
        const digits = (v?: string) => (v ?? '').replace(/\D/g, '');
        const ownMember = members.find(
          (m) => m.phone && digits(m.phone) === digits(user?.phone));
        if (!ownMember?.id) {
          return (
            <Card>
              <Text style={typography.heading}>Confirm your own details</Text>
              <Text style={typography.small}>
                No family member matches your signed-in phone
                {user?.phone ? ` (${user.phone})` : ''}, so there is
                nothing to confirm here. Details an organizer supplied
                stay unconfirmed until the person themselves confirms
                them after signing in with their phone.
              </Text>
            </Card>
          );
        }
        const fields = [
          ['date_of_birth', 'Date of birth (YYYY-MM-DD)',
            ownMember.date_of_birth_verified],
        ] as const;
        const unverified = fields.filter(
          ([key, , verified]) => ownDetails[key].trim() && !verified);
        return (
          <Card>
            <Text style={typography.heading}>Confirm your own details</Text>
            <Text style={typography.small}>
              For {ownMember.name}. An organizer may have supplied
              this when adding you; it stays unconfirmed, no birthday
              wish, until you confirm
              them yourself. Only you can confirm your own details.
              Correct anything wrong, then confirm.
            </Text>
            {fields.map(([key, label, verified]) => (
              <View key={key} style={{ gap: 4 }}>
                <TextField label={label} value={ownDetails[key]}
                  onChangeText={(v) => setOwnDetails(
                    (d) => ({ ...d, [key]: v }))}
                  autoCapitalize="none"
                  placeholder={key === 'date_of_birth' ? '1990-01-31' : undefined} />
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  {ownDetails[key].trim()
                    ? <Chip label={verified ? 'Confirmed' : 'Not confirmed yet'}
                        selected={!verified} />
                    : <Chip label="Not set" />}
                </View>
              </View>
            ))}
            <Button
              title={unverified.length
                ? 'These are my details — confirm them'
                : 'Save and confirm my details'}
              loading={busy}
              onPress={() => void act(async () => {
                const values = {
                  ...(ownDetails.date_of_birth.trim()
                    ? { date_of_birth: ownDetails.date_of_birth.trim() } : {}),
                };
                if (!Object.keys(values).length) {
                  throw new Error('Enter at least one detail to confirm.');
                }
                const result = await api.confirmMyDetails(ownMember.id!, {
                  confirm: Object.keys(values) as (
                    'date_of_birth')[],
                  ...values,
                });
                const confirmed = result.confirmed_fields ?? [];
                if (!confirmed.length) {
                  throw new Error(
                    'The server did not confirm any field. Check the '
                    + 'values and try again.');
                }
                const names: Record<string, string> = {
                  date_of_birth: 'date of birth',
                };
                return `Confirmed: ${confirmed
                  .map((f) => names[f] ?? 'detail').join(', ')}.`;
              }, 'own')} />
            {sectionNotice('own')}
          </Card>
        );
      })()}
      <Button title="Add / finish family members" variant="secondary"
        onPress={() => navigation.navigate('AddMembers')} />
      {consentMember?.id ? (
        <Card>
          <Text style={typography.heading}>Privacy choices</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {adultMembers.filter((m) => m.id).map((m) => (
              <Chip key={String(m.id)} label={m.name}
                selected={String(consentMember.id) === String(m.id)}
                onPress={() => setConsentMemberId(m.id)} />
            ))}
          </View>
          <Text style={typography.small}>
            For {consentMember.name}. All sharing is off by default.
            Children under 18 are kept private and have no sharing
            choices here.
          </Text>
          <ToggleRow label="Share phone with the Sunday team"
            value={consent.contact_sharing}
            onChange={(v) => setConsent((c) => ({ ...c, contact_sharing: v }))} />
          <ToggleRow label="Tag in thank-you posts"
            description="Facebook / Instagram usernames are never collected; this only allows tagging if already connected there."
            value={consent.social_tagging}
            onChange={(v) => setConsent((c) => ({ ...c, social_tagging: v }))} />
          <ToggleRow label="Use photo in thank-you posts" value={consent.photo}
            onChange={(v) => setConsent((c) => ({ ...c, photo: v }))} />
          <ToggleRow label="Birthday wishes (month/day only)"
            value={consent.birthday}
            onChange={(v) => setConsent((c) => ({ ...c, birthday: v }))} />
          <Button title="Save privacy choices" loading={busy}
            onPress={() => void act(async () => {
              await api.updateMemberConsents(consentMember.id!, consent);
              return 'Privacy choices saved.';
            }, 'privacy')} />
          {sectionNotice('privacy')}
        </Card>
      ) : null}
      <Button title="Join Annalakshmi at another shelter" variant="secondary"
        onPress={() => navigation.navigate('JoinProgram')} />
      <Button title="My service history" variant="secondary"
        onPress={() => navigation.navigate('MyHistory')} />
      <Button title="Change phone number" variant="secondary"
        onPress={() => navigation.navigate('PhoneChange')} />
    </Screen>
  );
}
