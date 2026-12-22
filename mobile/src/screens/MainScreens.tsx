import React, { useState } from 'react';
import { Share, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { Offer, Shelter, Shift } from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Loading,
  Notice, RecipeDetails, Screen, ShelterPicker, TextField,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { useShelters } from './OnboardingScreens';
import { ProgramSwitcher } from './ProgramScreens';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();

/** Plain-language labels (audit §5); raw API values never shown. */
const STATUS_LABELS: Record<string, string> = {
  open: 'Needs a family', unassigned: 'Needs a family', assigned: 'Confirmed', confirmed: 'Confirmed',
  waiting_for_pics: 'Waiting for pics', ready_for_post: 'Ready for post',
  offered: 'Waiting for your reply', accepted: 'Confirmed',
  declined: 'Declined', pending: 'Waiting', approved: 'Confirmed',
  rejected: 'Not this time', completed: 'Completed', cancelled: 'Cancelled',
  en_route: 'On our way', delivered: 'Delivered', scheduled: 'Planned',
  active: 'Active', waiting: 'Waiting', claimed: 'Substitute found',
  expired: 'Expired', none: 'No level yet',
};
const statusLabel = (status?: string | null) => (
  status ? (STATUS_LABELS[status]
    ?? status.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())) : '');
const roleLabel = (role?: string | null) => (
  role === 'cook' ? 'Cooking' : role === 'delivery' ? 'Delivering'
    : role === 'cook_delivery' ? 'Cooking and delivering' : '');
const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
const organizerLabel = (program?: {
  roles?: string[]; my_role?: string | null;
} | null) => {
  const all = program?.roles?.length ? program.roles
    : (program?.my_role ? [program.my_role] : []);
  const labels: string[] = [];
  if (all.some((r) => ['admin', 'supervisor', 'coordinator'].includes(r))) {
    labels.push('Organizer');
  }
  if (all.includes('volunteer')) labels.push('Volunteer');
  return labels.join(' · ') || 'Volunteer';
};

export { HomeScreen } from './HomeScreens';


const STAGES: [string, string][] = [
  ['unassigned', 'Needs a family'], ['confirmed', 'Confirmed'],
  ['waiting_for_pics', 'Waiting for pics'],
  ['ready_for_post', 'Ready for post'], ['completed', 'Completed'],
  ['cancelled', 'Cancelled'],
];
const stageOf = (s: Shift) => s.lifecycle_stage
  ?? (s.status === 'assigned' ? 'confirmed'
    : s.status === 'completed' ? 'completed'
    : s.status === 'cancelled' ? 'cancelled' : 'unassigned');

function SundayCard({ s, canManage, isHost, onDone }: {
  s: Shift; canManage: boolean; isHost: boolean;
  onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const [attendees, setAttendees] = useState(s.host_attendees ?? '');
  const [meal, setMeal] = useState(s.host_meal ?? '');
  const [meals, setMeals] = useState(
    s.host_meals_count ? String(s.host_meals_count) : '');
  const [familyName, setFamilyName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const stage = stageOf(s);
  const isPast = String(s.date) < localTodayISO();
  const placeholderFamily = !s.cook_family
    || ['my family', 'family', 'unknown'].includes(
      (s.cook_family.name ?? '').trim().toLowerCase());
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(undefined);
    try { await fn(); await onDone(); }
    catch (e) { setError(e instanceof Error ? e.message : 'That did not go through.'); }
    finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>{s.shelter?.name ?? 'Sunday service'}</Text>
      <Text style={typography.body}>
        {formatDate(s.date)}
        {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
        {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
      </Text>
      <Text style={typography.small}>
        Cooking: {s.cook_family?.name ?? 'needs a family'} · Delivering:{' '}
        {s.delivery_family?.name ?? 'needs a family'}
      </Text>
      <Chip label={s.lifecycle_label ?? statusLabel(stage)} selected />
      {s.cook_family ? (
        <Text style={typography.small}>
          Menu: {s.menu_names?.length ? s.menu_names.join(', ') : 'host to choose'}
        </Text>
      ) : null}
      {(isHost || canManage) && s.cook_family && !isPast
        && stage !== 'completed' && stage !== 'cancelled' ? (
        <Button title={s.menu_names?.length ? 'Change menu' : 'Choose menu'}
          variant="secondary"
          onPress={() => navigation.navigate('MenuPartyCard', { shiftId: s.id })} />
      ) : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {stage === 'waiting_for_pics' && (isHost || canManage) ? (
        <>
          <Text style={typography.small}>
            Upload pics, then confirm who attended, meal prepared,
            and number of meals.
          </Text>
          <Button title={`Upload pics${s.photo_count ? ` (${s.photo_count} added)` : ''}`}
            variant="secondary"
            onPress={() => navigation.navigate('PhotoUpload', { shiftId: s.id })} />
          {placeholderFamily ? (<>
            <Notice message="Add the host family's real name, so the thank-you post does not say 'My family'." tone="error" />
            <TextField label="Host family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family" />
          </>) : null}
          <TextField label="Who attended" value={attendees}
            onChangeText={setAttendees} placeholder="Names of everyone who cooked" />
          <TextField label="Meal prepared" value={meal}
            onChangeText={setMeal} placeholder="e.g. Rajma, rice and salad" />
          <TextField label="Number of meals" value={meals}
            onChangeText={setMeals} keyboardType="numeric" />
          <Button title="Confirm — ready for post" loading={busy}
            onPress={() => void act(() => api.hostSubmitSunday(s.id, {
              attendees: attendees.trim(), meal: meal.trim(),
              meals_count: Number(meals),
              ...(familyName.trim() ? { family_name: familyName.trim() } : {}),
            }))} />
        </>
      ) : null}
      {stage === 'ready_for_post' && canManage ? (
        <>
          <Text style={typography.small}>
            Copy this caption for Facebook / Instagram, add the pics
            ({s.photo_count ?? 0} uploaded), make the post, then confirm.
          </Text>
          {placeholderFamily ? (<>
            <Notice message="Host family name is still a placeholder. Add the real name before posting." tone="error" />
            <TextField label="Host family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family" />
          </>) : null}
          <Text selectable style={typography.body}>{s.post_caption ?? ''}</Text>
          <Button title="Copy / share caption" variant="secondary"
            onPress={() => void Share.share({ message: s.post_caption ?? '' })} />
          <Button title="Posted — mark completed" loading={busy}
            onPress={() => void act(() => api.confirmSundayPosted(s.id, familyName))} />
        </>
      ) : null}
      {canManage && stage !== 'waiting_for_pics' && stage !== 'ready_for_post' ? (
        <Button title="Assign a family / manage this Sunday" variant="secondary"
          onPress={() => navigation.navigate('ShiftManage', { shiftId: s.id })} />
      ) : null}
      {s.party_id ? (
        <Button title="Cook together: invite card" variant="ghost"
          onPress={() => navigation.navigate('PartyDetail',
            { partyId: s.party_id! })} />
      ) : null}
    </Card>
  );
}

export function ShiftsScreen() {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer, coordinatorShelterIds, user,
  } = useAuth();
  const { data, error, loading, reload } = useAsync(
    () => api.shifts(currentProgram?.slug), [currentProgram?.slug]);
  const canManage = (shelterId?: string | number) => isSupervisor
    || (isCoordinator && shelterId !== undefined
      && coordinatorShelterIds.includes(String(shelterId)));
  const [filter, setFilter] = useState<'needs' | 'upcoming' | 'all'>('needs');
  const today = localTodayISO();
  const sorted = [...(data ?? [])].sort(
    (a, b) => String(a.date).localeCompare(String(b.date)));
  const isOrganizer = isSupervisor || isCoordinator;
  const mine = (s: Shift) => Boolean(user?.family_id && (
    String(user.family_id) === String(s.cook_family?.id ?? '')
    || String(user.family_id) === String(s.delivery_family?.id ?? '')));
  const allNeeds = sorted.filter((s) => {
    const stage = stageOf(s);
    return stage === 'ready_for_post' || stage === 'waiting_for_pics'
      || (String(s.date) >= today
        && (stage === 'unassigned' || stage === 'confirmed'));
  });
  // Volunteers: own Sundays + nearest 6 open Sundays only. The full
  // unassigned list is organizer workload, not volunteer action.
  const needsAction = (isOrganizer ? allNeeds : [
    ...allNeeds.filter(mine),
    ...allNeeds.filter((s) => !mine(s) && stageOf(s) === 'unassigned'
      && String(s.date) >= today).slice(0, 6),
  ]).sort((a, b) => {
    const order: Record<string, number> = {
      ready_for_post: 0, waiting_for_pics: 1, unassigned: 2, confirmed: 3 };
    return (order[stageOf(a)] ?? 9) - (order[stageOf(b)] ?? 9)
      || String(a.date).localeCompare(String(b.date));
  });
  const upcoming = sorted.filter((s) => String(s.date) >= today
    && stageOf(s) !== 'cancelled');
  const visible = filter === 'needs' ? needsAction
    : filter === 'upcoming' ? upcoming : sorted;
  return (
    <Screen>
      <Text style={typography.title}>Sundays</Text>
      <Text style={typography.small}>
        {currentProgram?.brand_name ?? currentProgram?.name} · {organizerLabel(currentProgram)}.
        Fair turns: every family is offered 2 to 3 Sundays a year.
      </Text>
      {isVolunteer && !isOrganizer ? (
        <Text style={typography.small}>
          Your Sundays first, then the nearest open Sundays.
        </Text>
      ) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={`${isOrganizer ? 'Needs action' : 'Mine & open'} (${needsAction.length})`}
          selected={filter === 'needs'} onPress={() => setFilter('needs')} />
        <Chip label={`Upcoming (${upcoming.length})`}
          selected={filter === 'upcoming'} onPress={() => setFilter('upcoming')} />
        <Chip label="All Sundays" selected={filter === 'all'}
          onPress={() => setFilter('all')} />
      </View>
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : visible.length === 0
          ? <EmptyState title={filter === 'needs' ? 'Nothing for you right now' : 'No Sundays yet'}
              message={filter === 'needs'
                ? 'Your Sundays and the nearest open Sundays will appear here.'
                : 'Sundays will appear here once they are added.'} />
          : STAGES.map(([stage, label]) => {
              const rows = visible.filter((x) => stageOf(x) === stage);
              if (!rows.length) return null;
              return (
                <View key={stage} style={{ gap: 8 }}>
                  <Text style={typography.heading}>{label} ({rows.length})</Text>
                  {rows.map((s) => (
                    <SundayCard key={String(s.id)} s={s}
                      canManage={canManage(s.shelter?.id)}
                      isHost={Boolean(user?.family_id && s.cook_family?.id
                        && String(user.family_id) === String(s.cook_family.id))}
                      onDone={reload} />
                  ))}
                </View>
              );
            })}
      <Button title="Refresh" variant="ghost" onPress={reload} />
    </Screen>
  );
}

export function ShiftOfferScreen() {
  const { data, error, loading, reload } = useAsync(() => api.myOffers());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const [alternatesByOffer, setAlternatesByOffer] = useState<Record<string, Shift[]>>({});
  const act = async (offer: Offer, action: () => Promise<unknown>, done: string) => {
    setBusyId(String(offer.id)); setNotice(undefined); setActionError(undefined);
    try {
      const result = await action() as { alternates?: Shift[] } | undefined;
      if (result?.alternates?.length) {
        // Declining returns 3 other Sundays; keep them on screen to choose.
        setAlternatesByOffer((m) => ({ ...m, [String(offer.id)]: result.alternates ?? [] }));
        setNotice('No problem. Here are 3 other Sundays to choose from.');
      } else { setNotice(done); await reload(); }
    }
    catch (e) { setActionError(e instanceof Error ? e.message : 'That did not go through.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>A Sunday for your family</Text>
      <Text style={typography.small}>
        The same Sunday is sent on WhatsApp. Saying yes here confirms your
        family; reminders follow, and we can find a substitute if plans change.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No Sunday for your family right now"
              message="When a Sunday is offered to your family, it will appear here with other Sundays to choose from." />
          : (data ?? []).map((offer) => {
              const alternates = alternatesByOffer[String(offer.id)] ?? offer.alternates ?? [];
              const busy = busyId === String(offer.id);
              return (
                <Card key={String(offer.id)}>
                  <Text style={typography.heading}>
                    {offer.shift?.shelter?.name ?? 'Sunday service'}
                  </Text>
                  <Text style={typography.body}>{formatDate(offer.shift?.date)}</Text>
                  <Text style={typography.small}>
                    {offer.role ? `${roleLabel(offer.role)} · ` : ''}
                    Cooking: {offer.shift?.cook_family?.name ?? 'needs a family'} · Delivering:{' '}
                    {offer.shift?.delivery_family?.name ?? 'needs a family'}
                  </Text>
                  {offer.status ? <Chip label={statusLabel(offer.status)} /> : null}
                  {offer.status === 'offered' ? (
                    <>
                      <Button title="Yes, we can serve" loading={busy}
                        onPress={() => act(offer, () => api.acceptOffer(offer.id), 'Confirmed. Thank you for serving.')} />
                      <Button title="We can't this Sunday" variant="danger" disabled={busy}
                        onPress={async () => {
                          const ok = await confirmAction("We can't this Sunday?",
                            'We will offer this Sunday to another family and show you other Sundays to choose from.',
                            "We can't");
                          if (ok) void act(offer, () => api.declineOffer(offer.id),
                            'No problem. We will offer this Sunday to another family.');
                        }} />
                    </>
                  ) : null}
                  {offer.status === 'accepted' ? (
                    <Button title="Can't make it? Find a substitute" variant="secondary"
                      loading={busy}
                      onPress={async () => {
                        const ok = await confirmAction('Find a substitute?',
                          'Your family keeps this Sunday until another family confirms they can take it, so the shelter is never left without food.',
                          'Find a substitute');
                        if (ok) void act(offer, () => api.requestReplacement(offer.id),
                          'We are looking for a substitute. Your family keeps this Sunday until another family confirms.');
                      }} />
                  ) : null}
                  {alternates.length ? (
                    <View style={{ gap: 8 }}>
                      <Text style={typography.heading}>Or choose another Sunday</Text>
                      {alternates.slice(0, 3).map((alt) => (
                        <Button key={String(alt.id)} variant="secondary" disabled={busy}
                          title={`${formatDate(alt.date)}${alt.shelter?.name ? ` · ${alt.shelter.name}` : ''}`}
                          onPress={() => act(offer, () => api.chooseAlternate(offer.id, alt.id),
                            'Sunday chosen. Thank you for serving.')} />
                      ))}
                    </View>
                  ) : null}
                </Card>
              );
            })}
    </Screen>
  );
}

export function WaitlistScreen() {
  const { shelters, offline, loading: sheltersLoading } = useShelters();
  const { data, error, loading, reload } = useAsync(() => api.waitlist());
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const join = async () => {
    if (!shelter) { setActionError('Pick a shelter first.'); return; }
    if (Number(shelter.id) < 0) { setActionError('You appear to be offline. Reconnect to join the waitlist.'); return; }
    setBusy(true); setActionError(undefined);
    try { await api.joinWaitlist(shelter.id); setNotice(`On the waitlist for ${shelter.name}.`); await reload(); }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Could not join the waitlist.'); }
    finally { setBusy(false); }
  };
  const leave = async (id: string | number, name?: string) => {
    const ok = await confirmAction('Leave the waitlist?',
      `Your family will leave the waitlist${name ? ` for ${name}` : ''}. You can join again any time.`,
      'Leave waitlist');
    if (!ok) return;
    setBusy(true); setActionError(undefined); setNotice(undefined);
    try {
      await api.leaveWaitlist(id);
      setNotice(`Left the waitlist${name ? ` for ${name}` : ''}.`);
      await reload();
    } catch (e) { setActionError(e instanceof Error ? e.message : 'Could not leave the waitlist.'); }
    finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Waitlist</Text>
      <Text style={typography.body}>
        No Sunday open in the next 3 months? Join the waitlist, or cook
        together with another family instead. Either way your family stays
        in the rotation, and we will message you when a Sunday opens.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="Not on a waitlist" message="Pick a shelter below to join." />
          : (data ?? []).map((w) => (
              <Card key={String(w.id)}>
                <Text style={typography.body}>
                  {w.shelter_name ?? 'Shelter'} waitlist
                </Text>
                {w.position ? <Text style={typography.small}>Number {w.position} in line</Text> : null}
                {w.status ? <Chip label={statusLabel(w.status)} /> : null}
                {w.is_mine !== false
                  && (w.status === 'waiting' || w.status === 'offered') ? (
                  <Button title="Leave waitlist" variant="ghost" loading={busy}
                    onPress={() => void leave(w.id, w.shelter_name)} />
                ) : null}
              </Card>))}
      {sheltersLoading ? <Loading /> : (
        <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
      )}
      <Button title="Join waitlist" onPress={join} loading={busy} />
    </Screen>
  );
}

export function CookingPartiesScreen() {
  const navigation = useNav();
  const { currentProgram, isVolunteer } = useAuth();
  const { data, error, loading, reload } = useAsync(
    () => api.parties(currentProgram?.slug), [currentProgram?.slug]);
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const requestJoin = async (id: string | number) => {
    setBusyId(String(id)); setNotice(undefined); setActionError(undefined);
    try {
      await api.requestToJoinParty(id);
      setNotice('Asked to join. The host family replies first; their address is shared only after they accept. Cooking together counts as serving.');
      await reload();
    } catch (e) { setActionError(e instanceof Error ? e.message : 'Could not ask to join.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Cook together</Text>
      <Text style={typography.small}>
        Cook together with a host family when no Sunday is open. The host
        family accepts before any address is shared, and cooking together
        counts as serving.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      <Card>
        <Text style={typography.heading}>Offer to host / cook together</Text>
        <Text style={typography.small}>
          Hosting starts from a Sunday your family is cooking for: once a
          Sunday is yours, invite other families to cook together at your
          home from that Sunday&apos;s invite card.
        </Text>
        <Button title="See open Sundays" variant="secondary"
          onPress={() => navigation.navigate('OpenShifts')} />
      </Card>
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No host families listed yet"
              message="Families cooking together who welcome guests will appear here. You can also join a shelter waitlist, or offer to host from a Sunday your family is cooking for." />
          : (data ?? []).map((p) => (
              <Card key={String(p.id)}>
                <Text style={typography.heading}>{p.title ?? p.host_family?.name ?? 'Host family'}</Text>
                <Text style={typography.body}>
                  {formatDate(p.date)}{p.start_time ? ` · ${formatTime(p.start_time)}` : ''}
                  {p.area ? ` · ${p.area}` : ''}
                </Text>
                {p.capacity_guests !== undefined
                  ? <Text style={typography.small}>{Math.max(0, p.capacity_guests - (p.accepted_guest_count ?? 0))} {plural(Math.max(0, p.capacity_guests - (p.accepted_guest_count ?? 0)), 'guest spot', 'guest spots')} open</Text> : null}
                {p.invite_card?.shelter
                  ? <Text style={typography.small}>Serving {p.invite_card.shelter.name}</Text> : null}
                {p.address
                  ? <Text style={typography.body}>Host family address: {p.address}</Text>
                  : <Text style={typography.small}>Address shared after the host family accepts you.</Text>}
                {p.my_join_status
                  ? <Chip label={`You asked to join: ${statusLabel(p.my_join_status)}`} selected /> : null}
                <Button title="Invite card, menu and photos" variant="secondary"
                  onPress={() => navigation.navigate('PartyDetail', { partyId: p.id })} />
                {isVolunteer && !p.my_join_status && !p.invite_card?.is_host
                  && (p.capacity_guests === undefined
                    || (p.accepted_guest_count ?? 0) < p.capacity_guests) ? (
                  <Button title="Ask to join" loading={busyId === String(p.id)}
                    onPress={() => requestJoin(p.id)} />
                ) : null}
              </Card>))}
    </Screen>
  );
}

export function MenuPartyCardScreen(
  { route }: { route: { params?: { shiftId?: string | number } } },
) {
  const shiftId = route.params?.shiftId;
  const menus = useAsync(() => api.menus(shiftId), [shiftId]);
  const shift = useAsync(
    () => (shiftId ? api.shift(shiftId) : Promise.resolve(undefined)),
    [shiftId]);
  const [selected, setSelected] = useState<string[] | undefined>();
  const [custom, setCustom] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [newName, setNewName] = useState('');
  const [newCategory, setNewCategory] = useState('main');
  const [newDescription, setNewDescription] = useState('');
  const [newServes, setNewServes] = useState('50');
  const [newPrepTime, setNewPrepTime] = useState('');
  const [newIngredients, setNewIngredients] = useState('');
  const [newSupplies, setNewSupplies] = useState('');
  const [newPrepSteps, setNewPrepSteps] = useState('');
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const current = selected ?? (shift.data?.menu_items ?? []).map(String);
  const toggle = (id: string) => setSelected(
    current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);
  const addItem = async () => {
    if (newName.trim().length < 2) {
      setError('Give the new menu item a name first.'); return;
    }
    setAdding(true); setError(undefined); setNotice(undefined);
    try {
      const item = await api.createMenuItem({
        name: newName.trim(), category: newCategory,
        description: newDescription.trim() || undefined, shift_id: shiftId,
        serves: Number(newServes) || 50,
        prep_time_minutes: Number(newPrepTime) || undefined,
        ingredients: newIngredients.trim() || undefined,
        supplies: newSupplies.trim() || undefined,
        prep_steps: newPrepSteps.trim() || undefined,
      });
      setSelected([...new Set([...current, String(item.id)])]);
      setNewName(''); setNewDescription(''); setNewIngredients('');
      setNewSupplies(''); setNewPrepSteps(''); setNewPrepTime('');
      setShowAdd(false);
      setNotice(`Added “${item.name}” to the menu library and selected it for this Sunday. Tap Save menu to confirm.`);
      await menus.reload();
    } catch (e) {
      const body = (e as { body?: { item?: { id: string | number; name?: string } } })?.body;
      if (body?.item?.id) {
        setSelected([...new Set([...current, String(body.item.id)])]);
        setShowAdd(false);
        setNotice(e instanceof Error ? e.message : 'That item already exists and is selected.');
        await menus.reload();
      } else {
        setError(e instanceof Error ? e.message : 'Could not add the menu item.');
      }
    } finally { setAdding(false); }
  };
  const save = async () => {
    if (!shiftId) { setError('Open this from your Sunday to choose its menu.'); return; }
    if (!current.length && !custom.trim()) {
      setError('Pick at least one menu item, or write your own menu.'); return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const saved = await api.setSundayMenu(shiftId, {
        menu_item_ids: current, custom_menu: custom.trim() || undefined,
      });
      setSelected((saved.menu_items ?? []).map(String));
      setCustom('');
      setNotice(`Menu saved: ${(saved.menu_names ?? []).join(', ')}. It now shows on your Sunday and invite card.`);
      await shift.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the menu.');
    } finally { setBusy(false); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Menu for your Sunday</Text>
      {shift.data ? (
        <Text style={typography.body}>
          {formatDate(shift.data.date)} · {shift.data.shelter?.name ?? 'Sunday service'}
          {shift.data.meals_needed ? ` · ${shift.data.meals_needed} meals` : ''}
        </Text>
      ) : null}
      {shift.data?.menu_names?.length ? (
        <Notice message={`Current menu: ${shift.data.menu_names.join(', ')}`} tone="success" />
      ) : (
        <Text style={typography.small}>
          No menu chosen yet. Pick items below, or write your own
          (including a restaurant order), then save.
        </Text>
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {menus.loading || shift.loading ? <Loading />
        : menus.error ? <ErrorState message={menus.error} onRetry={menus.reload} />
        : (menus.data ?? []).length === 0
          ? <EmptyState title="Menu library is empty"
              message="Write your own menu below and save it for this Sunday." />
          : (menus.data ?? []).map((m) => (
              <Card key={String(m.id)}>
                <Text style={typography.heading}>{m.name ?? 'Menu'}</Text>
                <RecipeDetails item={m} meals={shift.data?.meals_needed} />
                <Button
                  title={current.includes(String(m.id)) ? 'Selected — tap to remove' : 'Select for this Sunday'}
                  variant={current.includes(String(m.id)) ? 'primary' : 'secondary'}
                  onPress={() => toggle(String(m.id))} />
              </Card>))}
      {showAdd ? (
        <Card>
          <Text style={typography.heading}>Add a menu item</Text>
          <Text style={typography.small}>
            Saved to your program menu library for everyone to reuse.
          </Text>
          <TextField label="Item name" value={newName} onChangeText={setNewName}
            placeholder="e.g. Paneer Butter Masala" />
          <Text style={typography.small}>Category</Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {[['main', 'Main'], ['side', 'Side'], ['dessert', 'Dessert'],
              ['drink', 'Drink'], ['restaurant', 'Restaurant'],
              ['custom', 'Custom']].map(([value, label]) => (
              <Chip key={value} label={label} selected={newCategory === value}
                onPress={() => setNewCategory(value)} />))}
          </View>
          <TextField label="Description (optional)" value={newDescription}
            onChangeText={setNewDescription}
            placeholder="e.g. Mild, no onion/garlic" />
          <TextField label="One batch serves (meals)" value={newServes}
            onChangeText={setNewServes} keyboardType="numeric"
            hint="Quantities below are per batch; the app scales batches to the Sunday's meals." />
          <TextField label="Prep time in minutes (optional)" value={newPrepTime}
            onChangeText={setNewPrepTime} keyboardType="numeric" />
          <TextField label="Ingredients per batch (optional)" value={newIngredients}
            onChangeText={setNewIngredients} multiline
            placeholder={'One per line, e.g.\nPaneer 2 kg\nTomatoes 3 kg'} />
          <TextField label="Supplies (optional)" value={newSupplies}
            onChangeText={setNewSupplies} multiline
            placeholder={'One per line, e.g.\n2 large foil trays'} />
          <TextField label="Prep steps (optional)" value={newPrepSteps}
            onChangeText={setNewPrepSteps} multiline
            placeholder="How to cook it, step by step" />
          <Button title="Add and select for this Sunday" loading={adding}
            onPress={() => void addItem()} />
          <Button title="Cancel" variant="ghost"
            onPress={() => setShowAdd(false)} />
        </Card>
      ) : (
        <Button title="Add a new menu item" variant="secondary"
          onPress={() => setShowAdd(true)} />
      )}
      <TextField label="Or write your own menu / restaurant order"
        value={custom} onChangeText={setCustom}
        placeholder="e.g. Pizza and salad from a restaurant" />
      <Button title="Save menu for this Sunday" loading={busy}
        onPress={() => void save()} />
      {shift.data?.party_id ? (
        <Text style={typography.small}>
          Saved menu appears on your cook-together invite card too.
        </Text>
      ) : null}
    </Screen>
  );
}

export function DeliveryRunScreen() {
  const { data, error, loading, reload } = useAsync(() => api.myDeliveryRuns());
  const [busyId, setBusyId] = useState<string | undefined>();
  const [actionError, setActionError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const setStatus = async (id: string | number, status: string) => {
    setBusyId(String(id)); setActionError(undefined);
    try {
      await api.updateDeliveryStatus(id, status);
      setNotice(status === 'delivered' ? 'Marked delivered. Thank you for serving.' : 'Marked on our way.');
      await reload();
    }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Could not update the delivery status.'); }
    finally { setBusyId(undefined); }
  };
  return (
    <Screen>
      <Text style={typography.title}>Delivery</Text>
      <Text style={typography.small}>
        Your phone number is shared only with your organizer and,
        on the day, the family delivering or cooking that Sunday.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : (data ?? []).length === 0
          ? <EmptyState title="No delivery assigned"
              message="When your family is delivering on a Sunday, the details appear here." />
          : (data ?? []).map((run) => (
              <Card key={String(run.id)}>
                <Text style={typography.heading}>{run.shift?.shelter?.name ?? 'Shelter delivery'}</Text>
                <Text style={typography.body}>{formatDate(run.shift?.date)}</Text>
                {run.shift?.shelter?.address ? <Text style={typography.body}>{run.shift.shelter.address}</Text> : null}
                {run.notes ? <Text style={typography.small}>{run.notes}</Text> : null}
                {run.status ? <Chip label={statusLabel(run.status)} /> : null}
                {run.family?.name ? <Text style={typography.small}>Family: {run.family.name}</Text> : null}
                {run.status !== 'delivered' ? (<>
                <Button title="On our way" variant="secondary" loading={busyId === String(run.id)}
                  disabled={run.status === 'en_route'}
                  onPress={() => setStatus(run.id, 'en_route')} />
                <Button title="Delivered" loading={busyId === String(run.id)}
                  onPress={async () => {
                    const ok = await confirmAction('Mark delivered?',
                      'This records the Sunday as served.', 'Delivered');
                    if (ok) void setStatus(run.id, 'delivered');
                  }} />
                </>) : <Chip label="Delivered" selected />}
              </Card>))}
    </Screen>
  );
}

export function RecognitionScreen() {
  const { shelters, offline } = useShelters();
  const [shelter, setShelter] = useState<Shelter | undefined>();
  const { currentProgram } = useAuth();
  const recognition = useAsync(
    () => api.recognition(currentProgram?.slug), [currentProgram?.slug]);
  const awards = useAsync(
    () => api.awards(shelter && Number(shelter.id) > 0 ? shelter.id : undefined),
    [shelter?.id]);
  return (
    <Screen>
      <Text style={typography.title}>Thank-you posts and levels</Text>
      <Text style={typography.body}>
        Thank-you levels, per shelter, by Sundays served in the last
        12 months: top 5 families are Platinum, the next 10 Gold, and every
        other serving family Silver. Cooking together counts as serving.
      </Text>
      <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
      <Text style={typography.heading}>Thank-you levels{shelter ? ` · ${shelter.name}` : ''}</Text>
      {awards.loading ? <Loading /> : awards.error ? <ErrorState message={awards.error} onRetry={awards.reload} />
        : (awards.data ?? []).length === 0
          ? <EmptyState title="No levels yet" message="Thank-you levels appear after Sundays are recorded." />
          : (awards.data ?? []).map((a, i) => (
              <Card key={String(a.family_id ?? i)}>
                <Text style={typography.body}>{a.family_name ?? 'Family'}</Text>
                <Chip label={a.tier && a.tier !== 'none'
                  ? a.tier.replace(/^./, (c) => c.toUpperCase()) : 'No level yet'} />
                {a.services_last_12m !== undefined
                  ? <Text style={typography.small}>{a.services_last_12m} {plural(a.services_last_12m, 'Sunday', 'Sundays')} served in the last 12 months</Text> : null}
              </Card>))}
      <Text style={typography.heading}>Recent thank-you posts</Text>
      {recognition.loading ? <Loading />
        : recognition.error ? <ErrorState message={recognition.error} onRetry={recognition.reload} />
        : (recognition.data ?? []).length === 0
          ? <EmptyState title="Nothing here yet" message="Thank-you posts for serving families will appear here." />
          : (recognition.data ?? []).map((r, i) => (
              <Card key={String(r.id ?? i)}>
                <Text style={typography.body}>{r.body ?? r.title ?? r.family_name ?? 'Thank you for serving.'}</Text>
                {r.shelter_name ? <Text style={typography.small}>{r.shelter_name}</Text> : null}
              </Card>))}
    </Screen>
  );
}

export function ProfilePrivacyScreen() {
  const navigation = useNav();
  const {
    user, signOut, currentProgram, isSupervisor, isCoordinator,
    isVolunteer, hasFamily, rolePrograms,
  } = useAuth();
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  return (
    <Screen>
      <Text style={typography.title}>Profile and privacy</Text>
      <Card>
        <Text style={typography.body}>
          {user?.name ?? 'Signed in'}{user?.phone ? ` · ${user.phone}` : ''}
        </Text>
        {currentProgram ? (
          <Text style={typography.small}>
            {currentProgram.brand_name ?? currentProgram.name} · {organizerLabel(currentProgram)}
          </Text>
        ) : null}
        {rolePrograms.length > 1 ? (
          <Text style={typography.small}>
            Your roles elsewhere: {rolePrograms
              .filter((p) => p.slug !== currentProgram?.slug)
              .map((p) => `${p.brand_name ?? p.name} (${organizerLabel(p)})`)
              .join(' · ')}
          </Text>
        ) : null}
        {hasFamily
          ? (family.loading ? <Loading />
            : family.error
              ? <Text style={typography.small}>Family profile: {family.error}</Text>
              : <Text style={typography.small}>
                  {family.data?.name ?? 'Family'}
                  {family.data?.members?.length
                    ? ` · ${family.data.members.length} ${plural(family.data.members.length, 'member', 'members')}` : ''}
                </Text>)
          : (
            <Text style={typography.small}>
              No family profile on this account.
              {(isSupervisor || isCoordinator)
                ? ' That is fine — organizing needs no family profile.'
                : ''}
            </Text>
          )}
      </Card>
      {rolePrograms.length > 1 ? <ProgramSwitcher /> : null}
      {hasFamily || isVolunteer ? (
        <>
          <Button title="Family profile, members, usernames and privacy" variant="secondary"
            onPress={() => navigation.navigate('FamilyProfile')} />
          <Button title="My service history" variant="secondary"
            onPress={() => navigation.navigate('MyHistory')} />
          <Button title="My shelters" variant="secondary"
            onPress={() => navigation.navigate('MyShelters')} />
          <Button title="Join Annalakshmi at another shelter" variant="secondary"
            onPress={() => navigation.navigate('JoinProgram')} />
        </>
      ) : (
        <Button title="Add a family to volunteer (optional)" variant="secondary"
          onPress={() => navigation.navigate('JoinProgram')} />
      )}
      <Button title="Change phone number (WhatsApp verified)" variant="secondary"
        onPress={() => navigation.navigate('PhoneChange')} />
      <Card>
        <Text style={typography.heading}>Who sees what</Text>
        <Text style={typography.small}>
          Your address and phone are visible only to your lead and shelter
          organizers and that Sunday&apos;s cooking and delivering families.
          Date of birth and Facebook / Instagram usernames stay private
          unless you turn sharing on in the family profile. Children under
          18 are never shown publicly. A host family&apos;s address is shared
          only after they accept a family who asked to join.
        </Text>
      </Card>
      {(isSupervisor || isCoordinator) ? (
        <Button title="Manage (shelters, Sundays, volunteers)" variant="secondary"
          onPress={() => navigation.navigate('ManageProgram')} />
      ) : null}
      {isSupervisor ? (
        <>
          <Button title="Annalakshmi settings" variant="secondary"
            onPress={() => navigation.navigate('ProgramSettings')} />
          <Button title="WhatsApp / Facebook / Instagram settings" variant="secondary"
            onPress={() => navigation.navigate('ChannelSettings')} />
          <Button title="Add a shelter (setup)" variant="secondary"
            onPress={() => navigation.navigate('ShelterEdit', {})} />
        </>
      ) : null}
      <Button title="Sign out" variant="danger" onPress={async () => {
        if (await confirmAction('Sign out?', 'You will need a WhatsApp code to sign in again.', 'Sign out')) {
          void signOut();
        }
      }} />
    </Screen>
  );
}
