import React, { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  DeliveryRun, Offer, Party, Replacement, Shelter, Shift,
  ShiftApplication, ShiftRole,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, FilterRow,
  ListRow, Loading, Notice, RecipeDetails, Screen, ShelterPicker,
  TextField, TextLink,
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


const stageOf = (s: Shift) => s.lifecycle_stage
  ?? (s.status === 'assigned' ? 'confirmed'
    : s.status === 'completed' ? 'completed'
    : s.status === 'cancelled' ? 'cancelled' : 'unassigned');

export type SundayFilter = 'needs' | 'mine' | 'open' | 'cook' | 'upcoming' | 'all';
export type SundayRoleFilter = 'all' | 'cook' | 'delivery' | 'together';

interface SundayExtras {
  party?: Party; offer?: Offer; application?: ShiftApplication;
  replacement?: Replacement; deliveryRun?: DeliveryRun;
}

/**
 * One Sunday card in the one Sundays list. Cook-together, offers,
 * asks, substitutes and delivery all fold into this card's detail;
 * there is no separate Cook / Open / Asked / Substitute list.
 * Exactly one gold primary action per card; the rest are text links.
 */
function SundayCard({ s, extras, canManage, isHost, isDelivery, isVolunteer,
  memberNames, myFamilyName, onDone }: {
  s: Shift; extras: SundayExtras; canManage: boolean; isHost: boolean;
  isDelivery: boolean; isVolunteer: boolean;
  memberNames: string[]; myFamilyName?: string;
  onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const { party, offer, application, replacement, deliveryRun } = extras;
  const stage = stageOf(s);
  const isPast = String(s.date) < localTodayISO();
  const placeholderFamily = !s.cook_family
    || ['my family', 'family', 'unknown'].includes(
      (s.cook_family.name ?? '').trim().toLowerCase());
  // Host submit prefilled from what we already know: saved host
  // fields first, then family members, the chosen menu, and the
  // Sunday's meals needed. The host only corrects, not retypes.
  const [attendees, setAttendees] = useState(s.host_attendees ?? '');
  const [meal, setMeal] = useState(s.host_meal ?? '');
  const [meals, setMeals] = useState(
    s.host_meals_count ? String(s.host_meals_count) : '');
  const [familyName, setFamilyName] = useState(
    placeholderFamily && isHost && myFamilyName
      && !['my family', 'family', 'unknown'].includes(myFamilyName.trim().toLowerCase())
      ? myFamilyName : '');
  const [detailOpen, setDetailOpen] = useState(false);
  const [askRole, setAskRole] = useState<ShiftRole | undefined>();
  const [alternates, setAlternates] = useState<Shift[]>(offer?.alternates ?? []);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    if (!attendees && memberNames.length) setAttendees(memberNames.join(', '));
    if (!meal && s.menu_names?.length) setMeal(s.menu_names.join(', '));
    if (!meals && s.meals_needed) setMeals(String(s.meals_needed));
    // Prefill once when the existing data arrives; never overwrite typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [memberNames.join('|'), (s.menu_names ?? []).join('|'), s.meals_needed]);

  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await fn() as { alternates?: Shift[] } | undefined;
      if (result?.alternates?.length) {
        setAlternates(result.alternates);
        setNotice('No problem. Choose another Sunday below, or leave it with us.');
      } else {
        if (done) setNotice(done);
        await onDone();
      }
    } catch (e) { setError(e instanceof Error ? e.message : 'That did not go through.'); }
    finally { setBusy(false); }
  };
  const confirmThen = async (title: string, message: string, label: string,
    fn: () => Promise<unknown>, done?: string) => {
    if (await confirmAction(title, message, label)) await act(fn, done);
  };

  const openRoles: ShiftRole[] = [];
  if (!s.cook_family && !s.delivery_family) openRoles.push('cook_delivery');
  if (!s.cook_family) openRoles.push('cook');
  if (!s.delivery_family) openRoles.push('delivery');
  const chosenAskRole = askRole && openRoles.includes(askRole)
    ? askRole : openRoles[0];
  const canAsk = isVolunteer && !isHost && !isDelivery && !isPast
    && stage !== 'completed' && stage !== 'cancelled'
    && openRoles.length > 0 && application?.status !== 'pending'
    && offer?.status !== 'offered';
  const spotsLeft = party?.capacity_guests !== undefined
    ? Math.max(0, party.capacity_guests - (party.accepted_guest_count ?? 0))
    : party?.invite_card?.spots_left;
  const canJoinParty = Boolean(party && isVolunteer && !isHost
    && !party.my_join_status && !party.invite_card?.is_host
    && (spotsLeft === undefined || spotsLeft > 0) && !isPast);
  const replacementOpen = replacement?.status === 'open'
    && !replacement.is_mine && isVolunteer && !isPast;
  const replacementClaimed = replacement?.status === 'claimed'
    && Boolean(replacement.is_mine || canManage);
  const deliveryMine = Boolean(deliveryRun && isDelivery
    && deliveryRun.status !== 'delivered');
  const hostSubmit = stage === 'waiting_for_pics' && (isHost || canManage);
  const readyManage = stage === 'ready_for_post' && canManage;

  // The one gold action, by urgency.
  let primary: React.ReactNode = null;
  if (offer?.status === 'offered') {
    primary = <Button title="Yes, we can serve" loading={busy}
      onPress={() => void act(() => api.acceptOffer(offer.id),
        'Confirmed. Thank you for serving.')} />;
  } else if (hostSubmit) {
    primary = <Button title="Confirm — ready for post" loading={busy}
      onPress={() => {
        if (!attendees.trim() || !meal.trim() || !(Number(meals) > 0)) {
          setError('Check who attended, the meal, and number of meals, then confirm.');
          return;
        }
        void act(() => api.hostSubmitSunday(s.id, {
          attendees: attendees.trim(), meal: meal.trim(),
          meals_count: Number(meals),
          ...(familyName.trim() ? { family_name: familyName.trim() } : {}),
        }), 'Thank you. This Sunday is ready for its thank-you post.');
      }} />;
  } else if (readyManage) {
    primary = <Button title="Review in ready / waiting queue" loading={busy}
      onPress={() => navigation.navigate('RecognitionQueue')} />;
  } else if (replacementClaimed && replacement) {
    primary = <Button title="Confirm substitute" loading={busy}
      onPress={() => void confirmThen('Confirm this substitute?',
        'This Sunday moves to the substitute family.', 'Confirm substitute',
        () => api.confirmReplacement(replacement.id),
        'Substitute confirmed. This Sunday has moved to the new family.')} />;
  } else if (replacementOpen && replacement) {
    primary = <Button title="We can take this Sunday" loading={busy}
      onPress={() => void confirmThen('Take this Sunday?',
        `Your family would serve on ${formatDate(s.date)}${s.shelter?.name ? ` at ${s.shelter.name}` : ''}. The other family keeps it until the swap is confirmed.`,
        'We can take it', () => api.claimReplacement(replacement.id),
        'Thank you. The other family (or the organizer) confirms the swap.')} />;
  } else if (deliveryMine && deliveryRun) {
    primary = <Button title="Delivered" loading={busy}
      onPress={() => void confirmThen('Mark delivered?',
        'This records the Sunday as served.', 'Delivered',
        () => api.updateDeliveryStatus(deliveryRun.id, 'delivered'),
        'Marked delivered. Thank you for serving.')} />;
  } else if (canAsk && chosenAskRole) {
    primary = <Button loading={busy}
      title={`We can ${chosenAskRole === 'cook_delivery' ? 'cook and deliver'
        : chosenAskRole === 'cook' ? 'cook' : 'deliver'} this Sunday`}
      onPress={() => void act(() => api.applyForShift(s.id, chosenAskRole),
        'Thank you — you asked to serve. The organizer will confirm on WhatsApp.')} />;
  } else if (canJoinParty && party) {
    primary = <Button title="Ask to join cook-together" loading={busy}
      onPress={() => void act(() => api.requestToJoinParty(party.id),
        'Asked to join. The host family replies first; their address is shared only after they accept.')} />;
  } else if (canManage && !isPast && stage !== 'completed'
    && stage !== 'cancelled') {
    primary = <Button title={s.cook_family && s.delivery_family
      ? 'Manage this Sunday' : 'Assign a family'} loading={busy}
      onPress={() => navigation.navigate('ShiftManage', { shiftId: s.id })} />;
  }

  return (
    <Card>
      <Text style={typography.heading}>{s.shelter?.name ?? 'Sunday service'}</Text>
      <Text style={typography.body}>
        {formatDate(s.date)}
        {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
        {s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
        {isHost ? ' · your family cooks' : isDelivery ? ' · your family delivers' : ''}
      </Text>
      <Text style={typography.small}>
        Cooking: {s.cook_family?.name ?? 'needs a family'} · Delivering:{' '}
        {s.delivery_family?.name ?? 'needs a family'}
        {party ? ` · cook-together${spotsLeft !== undefined ? `, ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}` : ''}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={s.lifecycle_label ?? statusLabel(stage)} selected />
        {offer?.status === 'offered' ? <Chip label="Waiting for your reply" /> : null}
        {application?.status === 'pending'
          ? <Chip label="You asked — waiting for organizer" /> : null}
        {party?.my_join_status
          ? <Chip label={`Cook-together: ${statusLabel(party.my_join_status)}`} /> : null}
        {replacement?.status === 'open'
          ? <Chip label={replacement.is_mine
            ? 'Looking for a substitute' : 'Substitute needed'} /> : null}
        {replacement?.status === 'claimed'
          ? <Chip label="Substitute found — confirm" /> : null}
      </View>
      {s.cook_family ? (
        <Text style={typography.small}>
          Menu: {s.menu_names?.length ? s.menu_names.join(', ') : 'host to choose'}
        </Text>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {hostSubmit ? (<>
        <Text style={typography.small}>
          Prefilled from your family, menu and this Sunday — correct
          anything, add pics, then confirm.
          {s.photo_count ? ` ${s.photo_count} pic${s.photo_count === 1 ? '' : 's'} added.` : ''}
        </Text>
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
      </>) : null}
      {canAsk && openRoles.length > 1 ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {openRoles.map((role) => (
            <Chip key={role} selected={chosenAskRole === role}
              label={role === 'cook_delivery' ? 'Cook + deliver'
                : role === 'cook' ? 'Cook' : 'Deliver'}
              onPress={() => setAskRole(role)} />
          ))}
        </View>
      ) : null}
      {primary}
      {offer?.status === 'offered' ? (
        <TextLink danger title="We can't this Sunday" disabled={busy}
          onPress={() => void confirmThen("We can't this Sunday?",
            'We will offer this Sunday to another family and show you other Sundays to choose from.',
            "We can't", () => api.declineOffer(offer.id),
            'No problem. We will offer this Sunday to another family.')} />
      ) : null}
      {alternates.length && offer ? (
        <View style={{ gap: 4 }}>
          <Text style={typography.small}>Or choose another Sunday:</Text>
          {alternates.slice(0, 3).map((alt) => (
            <TextLink key={String(alt.id)} disabled={busy}
              title={`${formatDate(alt.date)}${alt.shelter?.name ? ` · ${alt.shelter.name}` : ''}`}
              onPress={() => void act(
                () => api.chooseAlternate(offer.id, alt.id),
                'Sunday chosen. Thank you for serving.')} />
          ))}
        </View>
      ) : null}
      <TextLink title={detailOpen ? 'Hide details' : 'Details · cook together · menu · pics'}
        onPress={() => setDetailOpen(!detailOpen)} />
      {detailOpen ? (
        <View style={{ gap: 4 }}>
          {party ? (<>
            <Text style={typography.small}>
              Cook together with {party.host_family?.name ?? 'the host family'}
              {party.area ? ` · ${party.area}` : ''}
              {party.address ? ` · ${party.address}`
                : ' · address shared after the host family accepts you.'}
            </Text>
            <TextLink title="Invite card and who asked to join"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: party.id })} />
            {canJoinParty && primary && canAsk ? (
              <TextLink title="Ask to join cook-together instead" disabled={busy}
                onPress={() => void act(() => api.requestToJoinParty(party.id),
                  'Asked to join. The host family replies first.')} />
            ) : null}
          </>) : isHost && !isPast ? (
            <Text style={typography.small}>
              Invite other families to cook together from your invite
              card once it appears here.
            </Text>
          ) : null}
          {(isHost || canManage) && s.cook_family && !isPast
            && stage !== 'completed' && stage !== 'cancelled' ? (
            <TextLink title={s.menu_names?.length ? 'Change menu' : 'Choose menu'}
              onPress={() => navigation.navigate('MenuPartyCard',
                { shiftId: s.id })} />
          ) : null}
          {(isHost || canManage) && stage !== 'completed' ? (
            <TextLink title={`Upload pics${s.photo_count ? ` (${s.photo_count} added)` : ''}`}
              onPress={() => navigation.navigate('PhotoUpload',
                { shiftId: s.id, partyId: s.party_id ?? undefined })} />
          ) : null}
          {deliveryMine && deliveryRun && deliveryRun.status !== 'en_route' ? (
            <TextLink title="On our way" disabled={busy}
              onPress={() => void act(
                () => api.updateDeliveryStatus(deliveryRun.id, 'en_route'),
                'Marked on our way.')} />
          ) : null}
          {offer?.status === 'accepted' && !replacement ? (
            <TextLink title="Can't make it? Find a substitute" disabled={busy}
              onPress={() => void confirmThen('Find a substitute?',
                'Your family keeps this Sunday until another family confirms they can take it.',
                'Find a substitute', () => api.requestReplacement(offer.id),
                'We are looking for a substitute. You keep this Sunday until another family confirms.')} />
          ) : null}
          {application?.status === 'pending' ? (
            <TextLink danger title="Withdraw my ask" disabled={busy}
              onPress={() => void confirmThen('Withdraw this ask?',
                'Your family will no longer be asking for this Sunday. You can ask again any time.',
                'Withdraw', () => api.withdrawApplication(application.id),
                'Ask withdrawn.')} />
          ) : null}
          {replacementClaimed && replacement ? (
            <TextLink danger title="Decline substitute" disabled={busy}
              onPress={() => void confirmThen('Decline this substitute?',
                'We will keep looking for another family for this Sunday.',
                'Decline', () => api.declineReplacementClaim(replacement.id),
                'Declined. We are still looking for a substitute.')} />
          ) : null}
          {replacement?.is_mine && replacement.status !== 'confirmed' ? (
            <TextLink title="Cancel — we can serve after all" disabled={busy}
              onPress={() => void confirmThen('Cancel looking for a substitute?',
                'Your family keeps this Sunday.', 'Keep our Sunday',
                () => api.cancelReplacement(replacement.id),
                'Cancelled. Your family keeps this Sunday.')} />
          ) : null}
          {canManage ? (
            <TextLink title="Assign / manage this Sunday"
              onPress={() => navigation.navigate('ShiftManage',
                { shiftId: s.id })} />
          ) : null}
          {readyManage ? (
            <Text style={typography.small}>
              Caption and pics are in the ready / waiting queue — one
              place to copy, post and mark completed.
            </Text>
          ) : null}
        </View>
      ) : null}
    </Card>
  );
}

/** Cook-together party with no Sunday in the list (rare): same card
 * shape, ask-to-join is its one gold action. */
function PartyOnlyCard({ party, isVolunteer, onDone }: {
  party: Party; isVolunteer: boolean; onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const spotsLeft = party.capacity_guests !== undefined
    ? Math.max(0, party.capacity_guests - (party.accepted_guest_count ?? 0))
    : party.invite_card?.spots_left;
  return (
    <Card>
      <Text style={typography.heading}>
        {party.title ?? party.host_family?.name ?? 'Cook together'}
      </Text>
      <Text style={typography.body}>
        {formatDate(party.date)}
        {party.start_time ? ` · ${formatTime(party.start_time)}` : ''}
        {party.area ? ` · ${party.area}` : ''}
      </Text>
      <Text style={typography.small}>
        Cook together
        {party.invite_card?.shelter ? ` · serving ${party.invite_card.shelter.name}` : ''}
        {spotsLeft !== undefined ? ` · ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}
        {party.address ? ` · ${party.address}` : ' · address shared after the host family accepts you.'}
      </Text>
      {party.my_join_status
        ? <Chip label={`You asked to join: ${statusLabel(party.my_join_status)}`} selected /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {isVolunteer && !party.my_join_status && !party.invite_card?.is_host
        && (spotsLeft === undefined || spotsLeft > 0) ? (
        <Button title="Ask to join cook-together" loading={busy}
          onPress={() => void (async () => {
            setBusy(true); setError(undefined);
            try {
              await api.requestToJoinParty(party.id);
              setNotice('Asked to join. The host family replies first.');
              await onDone();
            } catch (e) {
              setError(e instanceof Error ? e.message : 'Could not ask to join.');
            } finally { setBusy(false); }
          })()} />
      ) : null}
      <TextLink title="Invite card, menu and photos"
        onPress={() => navigation.navigate('PartyDetail', { partyId: party.id })} />
    </Card>
  );
}

/**
 * The one Sundays list. State filter (needs / mine / open / cook
 * together / upcoming / all) + role filter (cook / deliver / cook
 * together) + shelter filter replace the old Cook tab, Open
 * Sundays, Sundays we asked for, Substitutes, Delivery, Offer and
 * All Sundays (roster) screens. Deep links from Home / Manage /
 * Profile land here with a preset filter instead of a duplicate list.
 */
export function ShiftsScreen({ route }: {
  route?: { params?: { filter?: SundayFilter; role?: SundayRoleFilter;
    shelterId?: string } };
}) {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer,
    coordinatorShelterIds, user, hasFamily,
  } = useAuth();
  const slug = currentProgram?.slug;
  const bundle = useAsync(async () => {
    const shifts = await api.shifts(slug);
    const optional = await Promise.allSettled([
      api.parties(slug), api.myOffers(), api.myApplications(),
      api.replacements(slug, 'open'), api.replacements(slug, 'claimed'),
      api.myDeliveryRuns(),
      hasFamily ? api.myFamily() : Promise.resolve(undefined),
    ]);
    const pick = <T,>(i: number, fallback: T): T => (
      optional[i].status === 'fulfilled'
        ? (optional[i] as PromiseFulfilledResult<T>).value : fallback);
    return {
      shifts,
      parties: pick<Party[]>(0, []),
      offers: pick<Offer[]>(1, []),
      applications: pick<ShiftApplication[]>(2, []),
      replacements: [...pick<Replacement[]>(3, []), ...pick<Replacement[]>(4, [])],
      deliveryRuns: pick<DeliveryRun[]>(5, []),
      family: pick(6, undefined as Awaited<ReturnType<typeof api.myFamily>> | undefined),
    };
  }, [slug, hasFamily]);
  const [filter, setFilter] = useState<SundayFilter>(route?.params?.filter ?? 'needs');
  const [role, setRole] = useState<SundayRoleFilter>(route?.params?.role ?? 'all');
  const [shelterId, setShelterId] = useState<string>(route?.params?.shelterId ?? 'all');
  useEffect(() => {
    if (route?.params?.filter) setFilter(route.params.filter);
    if (route?.params?.role) setRole(route.params.role);
    if (route?.params?.shelterId) setShelterId(route.params.shelterId);
  }, [route?.params?.filter, route?.params?.role, route?.params?.shelterId]);

  const canManage = (id?: string | number) => isSupervisor
    || (isCoordinator && id !== undefined
      && coordinatorShelterIds.includes(String(id)));
  const isOrganizer = isSupervisor || isCoordinator;
  const today = localTodayISO();
  const data = bundle.data;
  const sorted = [...(data?.shifts ?? [])].sort(
    (a, b) => String(a.date).localeCompare(String(b.date)));
  const partyByShift = new Map<string, Party>();
  for (const p of data?.parties ?? []) {
    if (p.shift) partyByShift.set(String(p.shift), p);
  }
  const shiftIds = new Set(sorted.map((s) => String(s.id)));
  const partyOnly = (data?.parties ?? []).filter(
    (p) => !p.shift || !shiftIds.has(String(p.shift)));
  const offerByShift = new Map((data?.offers ?? [])
    .filter((o) => o.shift?.id).map((o) => [String(o.shift!.id), o]));
  const applicationByShift = new Map((data?.applications ?? [])
    .filter((a) => a.status === 'pending')
    .map((a) => [String(a.shift), a]));
  const replacementByShift = new Map((data?.replacements ?? [])
    .map((r) => [String(r.shift), r]));
  const deliveryByShift = new Map((data?.deliveryRuns ?? [])
    .filter((r) => r.shift?.id).map((r) => [String(r.shift!.id), r]));
  const mine = (s: Shift) => Boolean(user?.family_id && (
    String(user.family_id) === String(s.cook_family?.id ?? '')
    || String(user.family_id) === String(s.delivery_family?.id ?? '')));
  const extrasFor = (s: Shift): SundayExtras => ({
    party: partyByShift.get(String(s.id))
      ?? (s.party_id ? (data?.parties ?? []).find(
        (p) => String(p.id) === String(s.party_id)) : undefined),
    offer: offerByShift.get(String(s.id)),
    application: applicationByShift.get(String(s.id)),
    replacement: replacementByShift.get(String(s.id)),
    deliveryRun: deliveryByShift.get(String(s.id)),
  });
  const needsAction = (s: Shift) => {
    const stage = stageOf(s);
    const ex = extrasFor(s);
    if (ex.offer?.status === 'offered') return true;
    if (stage === 'waiting_for_pics' && (mine(s) || canManage(s.shelter?.id))) return true;
    if (stage === 'ready_for_post' && canManage(s.shelter?.id)) return true;
    if (ex.replacement && (ex.replacement.status === 'claimed'
      ? ex.replacement.is_mine || canManage(s.shelter?.id)
      : isVolunteer && !ex.replacement.is_mine)) return true;
    if (String(s.date) < today || stage === 'completed' || stage === 'cancelled') return false;
    if (isOrganizer && canManage(s.shelter?.id)
      && (stage === 'unassigned' || !s.cook_family || !s.delivery_family)) return true;
    return mine(s) || (isVolunteer && (!s.cook_family || !s.delivery_family));
  };
  const matchesState = (s: Shift) => {
    const stage = stageOf(s);
    switch (filter) {
      case 'needs': return needsAction(s);
      case 'mine': return mine(s) || Boolean(extrasFor(s).application)
        || extrasFor(s).offer?.status === 'offered';
      case 'open': return String(s.date) >= today
        && stage !== 'completed' && stage !== 'cancelled'
        && (!s.cook_family || !s.delivery_family
          || extrasFor(s).replacement?.status === 'open');
      case 'cook': return Boolean(s.party_id || extrasFor(s).party);
      case 'upcoming': return String(s.date) >= today && stage !== 'cancelled';
      default: return true;
    }
  };
  const matchesRole = (s: Shift) => {
    if (role === 'all') return true;
    if (role === 'together') return Boolean(s.party_id || extrasFor(s).party);
    if (role === 'cook') return mine(s)
      ? String(user?.family_id) === String(s.cook_family?.id ?? '')
      : !s.cook_family || canManage(s.shelter?.id);
    return mine(s)
      ? String(user?.family_id) === String(s.delivery_family?.id ?? '')
      : !s.delivery_family || canManage(s.shelter?.id);
  };
  const shelters = [...new Map(sorted
    .filter((s) => s.shelter?.name)
    .map((s) => [String(s.shelter!.id ?? s.shelter!.name), s.shelter!.name])).entries()];
  const visible = sorted.filter((s) => matchesState(s) && matchesRole(s)
    && (shelterId === 'all' || String(s.shelter?.id ?? s.shelter?.name) === shelterId))
    .sort((a, b) => {
      if (filter !== 'needs') return String(a.date).localeCompare(String(b.date));
      const rank = (s: Shift) => {
        const ex = extrasFor(s);
        if (ex.offer?.status === 'offered') return 0;
        if (stageOf(s) === 'ready_for_post') return 1;
        if (stageOf(s) === 'waiting_for_pics') return 2;
        if (ex.replacement) return 3;
        if (mine(s)) return 4;
        return 5;
      };
      return rank(a) - rank(b) || String(a.date).localeCompare(String(b.date));
    });
  const visibleParties = (filter === 'cook' || filter === 'needs'
    || filter === 'open' || filter === 'upcoming')
    && (role === 'all' || role === 'together')
    ? partyOnly.filter((p) => String(p.date ?? '') >= today) : [];
  const countFor = (f: SundayFilter) => sorted.filter((s) => {
    const keep = filter;
    // Count with the same predicate by temporarily evaluating inline.
    const stage = stageOf(s);
    const ok = f === 'needs' ? needsAction(s)
      : f === 'mine' ? mine(s) || Boolean(extrasFor(s).application)
      : f === 'open' ? String(s.date) >= today && stage !== 'completed'
        && stage !== 'cancelled' && (!s.cook_family || !s.delivery_family)
      : f === 'cook' ? Boolean(s.party_id || extrasFor(s).party)
      : f === 'upcoming' ? String(s.date) >= today && stage !== 'cancelled'
      : true;
    void keep;
    return ok;
  }).length + (f === 'cook' ? partyOnly.length : 0);
  const memberNames = (data?.family?.members ?? [])
    .map((m) => m.name).filter(Boolean);

  return (
    <Screen>
      <Text style={typography.title}>Sundays</Text>
      <Text style={typography.small}>
        {currentProgram?.brand_name ?? currentProgram?.name} · {organizerLabel(currentProgram)}.
        One list for serving, cooking together, substitutes and delivery.
        Fair turns: every family is offered 2 to 3 Sundays a year.
      </Text>
      <FilterRow value={filter} onChange={setFilter} options={[
        ['needs', `Needs action (${countFor('needs')})`],
        ['mine', `Mine (${countFor('mine')})`],
        ['open', `Open (${countFor('open')})`],
        ['cook', `Cook together (${countFor('cook')})`],
        ['upcoming', `Upcoming (${countFor('upcoming')})`],
        ['all', 'All'],
      ]} />
      <FilterRow value={role} onChange={setRole} options={[
        ['all', 'All roles'], ['cook', 'Cooking'],
        ['delivery', 'Delivering'], ['together', 'Cook together'],
      ]} />
      {shelters.length > 1 ? (
        <FilterRow value={shelterId} onChange={setShelterId} options={[
          ['all', 'All shelters'], ...shelters,
        ]} />
      ) : null}
      {bundle.loading ? <Loading />
        : bundle.error ? <ErrorState message={bundle.error} onRetry={bundle.reload} />
        : visible.length === 0 && visibleParties.length === 0
          ? <EmptyState
              title={filter === 'needs' ? 'Nothing needs you right now'
                : filter === 'cook' ? 'No cook-together Sundays here'
                : filter === 'open' ? 'No open Sundays right now'
                : 'No Sundays match'}
              message={filter === 'open'
                ? 'Join a shelter waitlist and we will message you when a Sunday opens, or cook together with another family.'
                : 'Try another filter above, or join a shelter waitlist to stay in the rotation.'}
              actionTitle={filter === 'open' ? 'Join a shelter waitlist' : 'See open Sundays'}
              onAction={() => (filter === 'open'
                ? navigation.navigate('Waitlist')
                : setFilter('open'))} />
          : (<>
              {visible.map((s) => (
                <SundayCard key={String(s.id)} s={s} extras={extrasFor(s)}
                  canManage={canManage(s.shelter?.id)}
                  isHost={Boolean(user?.family_id && s.cook_family?.id
                    && String(user.family_id) === String(s.cook_family.id))}
                  isDelivery={Boolean(user?.family_id && s.delivery_family?.id
                    && String(user.family_id) === String(s.delivery_family.id))}
                  isVolunteer={isVolunteer} memberNames={memberNames}
                  myFamilyName={data?.family?.name}
                  onDone={bundle.reload} />
              ))}
              {visibleParties.map((p) => (
                <PartyOnlyCard key={String(p.id)} party={p}
                  isVolunteer={isVolunteer} onDone={bundle.reload} />
              ))}
            </>)}
      <TextLink title="Join a shelter waitlist"
        onPress={() => navigation.navigate('Waitlist')} />
      <TextLink title="Refresh" onPress={bundle.reload} />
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
          ? <EmptyState title="Not on a waitlist" message="Next: pick a shelter below, then Join waitlist." />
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
              message="Next: write your own menu below (or add a menu item), then Save menu." />
          : (menus.data ?? []).map((m) => (
              <Card key={String(m.id)}>
                <Text style={typography.heading}>{m.name ?? 'Menu'}</Text>
                <RecipeDetails item={m} meals={shift.data?.meals_needed} />
                <Chip selected={current.includes(String(m.id))}
                  label={current.includes(String(m.id)) ? 'Selected — tap to remove' : 'Select for this Sunday'}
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
          <Button title="Add and select for this Sunday" variant="secondary"
            loading={adding} onPress={() => void addItem()} />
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

/**
 * Profile split into Family / Shelters / History sections (one
 * screen, segmented) instead of a stack of equal buttons leading
 * to three more lists. Each section shows its summary inline and
 * has one gold primary action; account/organizer links are text.
 */
export function ProfilePrivacyScreen() {
  const navigation = useNav();
  const {
    user, signOut, currentProgram, isSupervisor, isCoordinator,
    isVolunteer, hasFamily, rolePrograms,
  } = useAuth();
  const [section, setSection] = useState<'family' | 'shelters' | 'history'>('family');
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  const slug = currentProgram?.slug;
  const mappings = useAsync(
    () => (slug && isVolunteer
      ? api.myShelterMappings(slug) : Promise.resolve([])),
    [slug, isVolunteer]);
  const history = useAsync(
    () => (hasFamily ? api.myHistory() : Promise.resolve(undefined)),
    [hasFamily]);
  const joined = (mappings.data ?? []).filter((m) => m.joined ?? m.is_active);
  const totals = history.data?.totals;
  const recent = (history.data?.programs ?? [])
    .flatMap((p) => p.past_shifts).slice(0, 3);

  return (
    <Screen>
      <Text style={typography.title}>Profile</Text>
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
      </Card>
      {rolePrograms.length > 1 ? <ProgramSwitcher /> : null}
      <FilterRow value={section} onChange={setSection} options={[
        ['family', 'Family'], ['shelters', 'Shelters'], ['history', 'History'],
      ]} />
      {section === 'family' ? (
        <Card>
          <Text style={typography.heading}>Family</Text>
          {hasFamily
            ? (family.loading ? <Loading />
              : family.error
                ? <Text style={typography.small}>Family profile: {family.error}</Text>
                : (<>
                    <Text style={typography.body}>
                      {family.data?.name ?? 'Family'}
                      {family.data?.members?.length
                        ? ` · ${family.data.members.length} ${plural(family.data.members.length, 'member', 'members')}` : ''}
                    </Text>
                    {(family.data?.members ?? []).map((m) => (
                      <Text key={String(m.id ?? m.name)} style={typography.small}>
                        {m.name}{m.is_primary ? ' · primary' : ''}
                        {m.is_minor ? ' · under 18' : ''}
                      </Text>
                    ))}
                    {[family.data?.city, family.data?.area].filter(Boolean).length ? (
                      <Text style={typography.small}>
                        {[family.data?.city, family.data?.area]
                          .filter(Boolean).join(' · ')}
                      </Text>
                    ) : null}
                  </>))
            : (
              <Text style={typography.small}>
                No family profile on this account.
                {(isSupervisor || isCoordinator)
                  ? ' That is fine — organizing needs no family profile.'
                  : ' Add your family to volunteer.'}
              </Text>
            )}
          <Button title={hasFamily || isVolunteer
            ? 'Edit family, members and privacy' : 'Add a family to volunteer'}
            onPress={() => navigation.navigate(
              hasFamily || isVolunteer ? 'FamilyProfile' : 'JoinProgram')} />
          <Text style={typography.small}>
            Who sees what: your address and phone are visible only to
            your lead and shelter organizers and that Sunday&apos;s
            cooking and delivering families. Date of birth stays
            private unless you turn sharing on. Children under 18 are
            never shown publicly. A host family&apos;s address is
            shared only after they accept a family who asked to join.
          </Text>
        </Card>
      ) : null}
      {section === 'shelters' ? (
        <Card>
          <Text style={typography.heading}>Shelters</Text>
          {!isVolunteer ? (
            <Text style={typography.small}>
              Add your family as volunteers first, then pick shelters
              to serve at.
            </Text>
          ) : mappings.loading ? <Loading />
            : mappings.error
              ? <Text style={typography.small}>{mappings.error}</Text>
              : joined.length === 0
                ? <Text style={typography.small}>
                    No shelter joined yet. Join one so Sundays there can
                    be offered to your family.
                  </Text>
                : joined.map((m) => (
                  <ListRow key={String(m.id)} title={m.shelter_name}
                    subtitle={[m.shelter_city, m.shelter_area]
                      .filter(Boolean).join(' · ')
                      + (m.preferred ? ' · ask us first' : '')} />
                ))}
          <Button title={joined.length ? 'Join or leave shelters' : 'Pick a shelter'}
            onPress={() => navigation.navigate(
              isVolunteer ? 'MyShelters' : 'JoinProgram')} />
          <TextLink title="Join Annalakshmi at another shelter"
            onPress={() => navigation.navigate('JoinProgram')} />
          <TextLink title="Shelter waitlist"
            onPress={() => navigation.navigate('Waitlist')} />
        </Card>
      ) : null}
      {section === 'history' ? (
        <Card>
          <Text style={typography.heading}>History</Text>
          {!hasFamily ? (
            <Text style={typography.small}>
              Service history appears here once your family serves.
            </Text>
          ) : history.loading ? <Loading />
            : history.error
              ? <Text style={typography.small}>{history.error}</Text>
              : totals ? (<>
                  <Text style={typography.body}>
                    {totals.service_records}{' '}
                    {plural(totals.service_records, 'Sunday', 'Sundays')} served ·{' '}
                    {totals.meals_served} meals · {totals.services_last_12m} in
                    the last 12 months · {totals.upcoming} upcoming
                  </Text>
                  {recent.map((o) => (
                    <Text key={String(o.id)} style={typography.small}>
                      {formatDate(o.shift?.date)}
                      {o.shift?.shelter?.name ? ` · ${o.shift.shelter.name}` : ''}
                      {o.role ? ` · ${roleLabel(o.role)}` : ''}
                    </Text>
                  ))}
                </>)
              : <Text style={typography.small}>No history yet.</Text>}
          <Button title="See full service history"
            onPress={() => navigation.navigate('MyHistory')} />
          <TextLink title="My upcoming Sundays"
            onPress={() => navigation.navigate('Tabs',
              { screen: 'Shifts', params: { filter: 'mine' } })} />
        </Card>
      ) : null}
      <TextLink title="Change phone number (WhatsApp verified)"
        onPress={() => navigation.navigate('PhoneChange')} />
      {(isSupervisor || isCoordinator) ? (
        <TextLink title="Manage shelters, Sundays and volunteers"
          onPress={() => navigation.navigate('Tabs', { screen: 'Manage' })} />
      ) : null}
      {isSupervisor ? (<>
        <TextLink title="Annalakshmi settings"
          onPress={() => navigation.navigate('ProgramSettings')} />
        <TextLink title="WhatsApp / Facebook / Instagram settings"
          onPress={() => navigation.navigate('ChannelSettings')} />
        <TextLink title="Add a shelter (setup)"
          onPress={() => navigation.navigate('ShelterEdit', {})} />
      </>) : null}
      <TextLink danger title="Sign out" onPress={async () => {
        if (await confirmAction('Sign out?', 'You will need a WhatsApp code to sign in again.', 'Sign out')) {
          void signOut();
        }
      }} />
    </Screen>
  );
}
