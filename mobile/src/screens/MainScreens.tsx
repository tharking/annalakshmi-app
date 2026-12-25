import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  DeliveryRun, Offer, Party, Replacement, Shelter, Shift,
  ShiftApplication, ShiftRole,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, FilterRow,
  ListRow, Loading, Notice, RecipeDetails, Screen, ShelterPicker, SuppliesChecklist,
  TextField, TextLink,
} from '../components/ui';
import {
  AutoSchedulingStatusCard, lastSuccessfulCookingPartyDate, mainShelterOf,
} from '../components/guardrails';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { sundayActions } from '../utils/sundayActions';
import { displayName } from '../utils/displayName';
import { groupOffers } from '../utils/historyGroups';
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
export function GuestAskForm({ party, onDone }: {
  party: Party; onDone: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState(1);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  if (party.my_join_status === 'pending'
    || party.my_join_status === 'accepted') {
    return (<>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {party.my_join_request_id ? (
        <TextLink danger disabled={busy}
          title={party.my_join_status === 'accepted'
            ? 'Cancel our spot' : 'Withdraw our ask'}
          onPress={() => void (async () => {
            if (!await confirmAction(
              party.my_join_status === 'accepted'
                ? 'Cancel your spot?' : 'Withdraw your ask?',
              'The host family will be told right away.',
              party.my_join_status === 'accepted'
                ? 'Cancel spot' : 'Withdraw')) return;
            setBusy(true); setError(undefined);
            try {
              await api.withdrawJoinRequest(party.my_join_request_id!);
              setNotice('Done. The host family has been told.');
              await onDone();
            } catch (e) {
              setError(e instanceof Error ? e.message
                : 'Could not withdraw the ask.');
            } finally { setBusy(false); }
          })()} />
      ) : null}
    </>);
  }
  if (!open) {
    return (<>
      {notice ? <Notice message={notice} tone="success" /> : null}
      <Button title="Ask to join cook-together" loading={busy}
        onPress={() => setOpen(true)} />
    </>);
  }
  return (
    <View style={{ gap: 8 }}>
      <Text style={typography.small}>
        How many of you are coming? The host replies first; their
        address is shared only after they accept.
      </Text>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <Chip label="−" onPress={() => setCount(Math.max(1, count - 1))} />
        <Text style={typography.body}>
          {count} {count === 1 ? 'person' : 'people'}
        </Text>
        <Chip label="+" onPress={() => setCount(Math.min(20, count + 1))} />
      </View>
      <TextField label="Message for the host (optional)" value={message}
        onChangeText={setMessage} multiline
        placeholder="e.g. We can bring dessert" />
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Send ask to host" loading={busy}
        onPress={() => void (async () => {
          setBusy(true); setError(undefined);
          try {
            await api.requestToJoinParty(
              party.id, count, message.trim() || undefined);
            setNotice('Asked to join. The host family replies first.');
            setOpen(false);
            await onDone();
          } catch (e) {
            setError(e instanceof Error ? e.message
              : 'Could not ask to join.');
          } finally { setBusy(false); }
        })()} />
      <TextLink title="Cancel" onPress={() => setOpen(false)} />
    </View>
  );
}

function SundayCard({ s, extras, canManage, canManageShelter, isHost,
  isDelivery, isVolunteer, memberNames, myFamilyName, onDone }: {
  s: Shift; extras: SundayExtras; canManage: boolean;
  canManageShelter?: (id?: string | number) => boolean; isHost: boolean;
  isDelivery: boolean; isVolunteer: boolean;
  memberNames: string[]; myFamilyName?: string;
  onDone: () => Promise<void>;
}) {
  const navigation = useNav();
  const { party, offer, application, replacement, deliveryRun } = extras;
  const actions = sundayActions(stageOf(s), String(s.date),
    localTodayISO(), Boolean(s.cook_family));
  const stage = actions.stage;
  const linked = s.linked_shifts ?? s.group?.linked_shifts ?? [];
  const grouped = linked.length > 0;
  const totalMeals = s.total_meals ?? s.group?.total_meals
    ?? s.meals_needed ?? 0;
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
  const [prefillLoading, setPrefillLoading] = useState(false);
  const [prefillSource, setPrefillSource] = useState<string | undefined>();
  const edited = useRef({ attendees: false, meal: false, meals: false });
  const [detailOpen, setDetailOpen] = useState(false);
  // Host-submit starts as a one-line summary of the prefill; the
  // long form only opens when the host wants to correct something
  // (or must add the real family name).
  const [hostFormOpen, setHostFormOpen] = useState(false);
  const [askRole, setAskRole] = useState<ShiftRole | undefined>();
  const [alternates, setAlternates] = useState<Shift[]>(offer?.alternates ?? []);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    if (!attendees && memberNames.length) setAttendees(memberNames.join(', '));
    if (!meal && s.menu_names?.length) setMeal(s.menu_names.join(', '));
    if (!meals && totalMeals) setMeals(String(totalMeals));
    // Prefill once when the existing data arrives; never overwrite typing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [memberNames.join('|'), (s.menu_names ?? []).join('|'), totalMeals]);
  // Server prefill is the source of truth: attendees include accepted
  // cook-together guest families (client-side member names cannot),
  // meal from the menu, meals from the delivery run. Fields the host
  // already typed in are never overwritten; confirm waits for the
  // prefill so guest families are not silently dropped.
  const hostSubmitStage = actions.hostSubmit && (isHost || canManage);
  useEffect(() => {
    if (!hostSubmitStage) return;
    let live = true;
    setPrefillLoading(true);
    api.hostSubmitPrefill(s.id).then((pre) => {
      if (!live) return;
      if (!edited.current.attendees && pre.attendees) {
        setAttendees(pre.attendees);
      }
      if (!edited.current.meal && pre.meal) setMeal(pre.meal);
      if (!edited.current.meals && pre.meals_count) {
        setMeals(String(pre.meals_count));
      }
      if (pre.sources?.attendees === 'party') {
        setPrefillSource(
          'Who attended includes your cook-together guest families.');
      }
    }).catch(() => {
      // Offline/older backend: keep the client-side prefill above.
    }).finally(() => { if (live) setPrefillLoading(false); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hostSubmitStage, String(s.id)]);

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
  // Default ask is Cook, never cook+delivery by surprise.
  const chosenAskRole = askRole && openRoles.includes(askRole)
    ? askRole : openRoles.includes('cook') ? 'cook' : openRoles[0];
  const confirmServe = async (
    role: ShiftRole, action: 'accept' | 'ask') => {
    setBusy(true); setError(undefined);
    let preview = s.nearby_group_preview;
    try {
      preview = (await api.shift(s.id)).nearby_group_preview ?? preview;
    } catch { /* fall back to card data */ }
    setBusy(false);
    const groupedRole = role === 'cook_delivery';
    const shelters = groupedRole && preview?.shelters?.length
      ? preview.shelters
      : [{ name: s.shelter?.name ?? 'Shelter',
          meals_needed: s.meals_needed ?? 0 }];
    const bundleTotal = groupedRole && preview
      ? preview.total_meals
      : shelters.reduce((n, x) => n + (x.meals_needed ?? 0), 0);
    const lines = [
      `${formatDate(s.date)}${s.start_time ? ` · ${formatTime(s.start_time)}` : ''}`,
      `Your role: ${roleLabel(role)}`,
      ...shelters.map((x) => `${x.name}: ${x.meals_needed} meals`),
      `Total: ${bundleTotal} meals`,
      groupedRole && shelters.length > 1
        ? 'Nearby shelters are grouped into one cooking party. '
          + 'You can unlink a shelter later from this card if it is '
          + 'too much, including the main shelter.'
        : 'Nearby shelters are grouped only when one family cooks '
          + 'and delivers. You can unlink a shelter later if grouped.',
    ];
    const ok = await confirmAction(
      action === 'accept' ? 'Confirm this Sunday?' : 'Ask to serve?',
      lines.join('\n'),
      action === 'accept' ? 'Yes, we can serve' : 'Send ask');
    if (!ok) return;
    if (action === 'accept' && offer) {
      await act(() => api.acceptOffer(offer.id),
        `Confirmed. Thank you for serving. Total ${bundleTotal} meals `
        + `across ${shelters.length} ${plural(shelters.length, 'shelter', 'shelters')}.`);
    } else {
      await act(() => api.applyForShift(s.id, role),
        `Thank you, you asked to serve. Total ${bundleTotal} meals. `
        + 'The organizer will confirm on WhatsApp.');
    }
  };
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
  // Confirm substitute is for exactly who the backend accepts:
  // the requesting family or the shelter's organizer (can_confirm).
  // canManage / canManageShelter are the older-backend fallback.
  const replacementClaimed = replacement?.status === 'claimed' && !isPast
    && Boolean(replacement.can_confirm ?? (replacement.is_mine
      || canManage
      || canManageShelter?.(replacement.shelter?.id)));
  const deliveryMine = Boolean(deliveryRun && isDelivery
    && deliveryRun.status !== 'delivered' && actions.delivery);
  const hostSubmit = actions.hostSubmit && (isHost || canManage);
  const readyManage = actions.readyForPost && canManage;

  // The one gold action, by urgency.
  let primary: React.ReactNode = null;
  if (offer?.status === 'offered' && actions.ask) {
    primary = <Button title="Yes, we can serve" loading={busy}
      onPress={() => void confirmServe(
        (offer.role as ShiftRole) ?? 'cook_delivery', 'accept')} />;
  } else if (hostSubmit && !(s.photo_count ?? 0)) {
    primary = <Button loading={busy} title="Add pics first"
      onPress={() => navigation.navigate('PhotoUpload',
        { shiftId: s.id, partyId: s.party_id ?? undefined })} />;
  } else if (hostSubmit) {
    primary = <Button loading={busy} disabled={prefillLoading}
      title={prefillLoading ? 'Loading who attended…'
        : 'Confirm, ready for post'}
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
    primary = <Button title="Review in Thank-you posts" loading={busy}
      onPress={() => navigation.navigate('RecognitionQueue',
        { tab: 'ready' })} />;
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
    primary = (
      <View style={{ flexDirection: 'row', gap: 8 }}>
        {deliveryRun.status !== 'en_route' ? (
          <View style={{ flex: 1 }}>
            <Button title="On our way" variant="secondary" loading={busy}
              onPress={() => void act(
                () => api.updateDeliveryStatus(deliveryRun.id, 'en_route'),
                'Marked on our way.')} />
          </View>
        ) : null}
        <View style={{ flex: 1 }}>
          <Button title="Delivered" loading={busy}
            onPress={() => void confirmThen('Mark delivered?',
              'This records the Sunday as served.', 'Delivered',
              () => api.updateDeliveryStatus(deliveryRun.id, 'delivered'),
              'Marked delivered. Thank you for serving.')} />
        </View>
      </View>);
  } else if (canManage && !isPast && stage !== 'completed'
    && stage !== 'cancelled') {
    // Organizer primary is organizing; own ask/join live in Details.
    primary = <Button loading={busy}
      title={(s.pending_applications ?? 0) > 0
        ? `Review ${s.pending_applications} ${plural(s.pending_applications!, 'ask', 'asks')}`
        : s.cook_family && s.delivery_family
          ? 'Manage this Sunday' : 'Assign a family'}
      onPress={() => navigation.navigate('ShiftManage', { shiftId: s.id })} />;
  } else if (canAsk && chosenAskRole) {
    primary = <Button loading={busy}
      title={`We can ${chosenAskRole === 'cook_delivery' ? 'cook and deliver'
        : chosenAskRole === 'cook' ? 'cook' : 'deliver'} this Sunday`}
      onPress={() => void confirmServe(chosenAskRole, 'ask')} />;
  } else if (canJoinParty && party) {
    primary = <GuestAskForm party={party} onDone={onDone} />;
  }

  return (
    <Card>
      <Text style={typography.heading}>
        {grouped
          ? [s.shelter?.name, ...linked.map((g) => g.name)]
            .filter(Boolean).join(' + ')
          : s.shelter?.name ?? 'Sunday service'}
      </Text>
      <Text style={typography.body}>
        {formatDate(s.date)}
        {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
        {grouped && totalMeals
          ? ` · ${totalMeals} meals total`
          : s.meals_needed ? ` · ${s.meals_needed} meals` : ''}
        {isHost ? ' · your family cooks' : isDelivery ? ' · your family delivers' : ''}
      </Text>
      <Text style={typography.small}>
        Cooking: {s.cook_family ? displayName(s.cook_family.name, 'host family') : 'needs a family'} · Delivering:{' '}
        {s.delivery_family ? displayName(s.delivery_family.name, 'delivery family') : 'needs a family'}
        {party ? ` · cook-together${spotsLeft !== undefined ? `, ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}` : ''}
      </Text>
      {grouped ? (<>
        <Text style={typography.small}>
          One grouped Sunday:{' '}
          {[`${s.shelter?.name ?? 'Primary'} (${s.meals_needed ?? 0})`,
            ...linked.map((g) => `${g.name} (${g.meals_needed})`)].join(' + ')}
          {' '}— cook {totalMeals} meals in one go, one menu, one
          cooking party, one delivery pickup
          {s.group?.delivery_pickup
            ? ` from ${s.group.delivery_pickup.address
              || `the host family's place${s.group.delivery_pickup.city ? ` in ${s.group.delivery_pickup.city}` : ''}`}`
            : ''}.
          {s.group?.basis === 'city_area'
            ? ' Grouped because they are in the same city or area.'
            : ''}
        </Text>
        {/* Host (or organizer) can drop the primary shelter too:
            the first linked shelter becomes the main one and the
            removed primary needs a family again. */}
        {stage === 'confirmed' && !isPast && linked.length
          && (isHost || canManage
            || canManageShelter?.(s.shelter?.id)
            || canManageShelter?.(linked[0].shelter_id)) ? (
            <TextLink danger disabled={busy}
              title={`Remove ${s.shelter?.name ?? 'main shelter'} (${s.meals_needed ?? 0} meals)`}
              onPress={() => void confirmThen(
                `Remove ${s.shelter?.name ?? 'main shelter'}?`,
                `Remove ${s.shelter?.name ?? 'the main shelter'} `
                + `(${s.meals_needed ?? 0} meals), the main shelter, `
                + `from this grouped Sunday? It will need a family `
                + `again and the organizer will be notified. `
                + `${linked[0].name} becomes the main shelter. `
                + `Meals removed: ${s.meals_needed ?? 0}. `
                + `New total to cook: `
                + `${totalMeals - (s.meals_needed ?? 0)} meals.`,
                `Remove ${s.shelter?.name ?? 'main shelter'}`,
                () => api.unlinkLinkedShift(s.id),
                `${s.shelter?.name ?? 'Main shelter'} removed `
                + `(${s.meals_needed ?? 0} meals removed). It now `
                + `needs a family; ${linked[0].name} is now the main `
                + `shelter and the new total to cook is `
                + `${totalMeals - (s.meals_needed ?? 0)} meals.`)} />
          ) : null}
        {/* Host (or organizer) can drop one linked shelter they
            cannot cook for; it needs a family again. */}
        {stage === 'confirmed' && !isPast ? linked
          .filter((g) => isHost || canManage
            || canManageShelter?.(g.shelter_id))
          .map((g) => (
            <TextLink key={g.shift_id} danger disabled={busy}
              title={`Unlink ${g.name} (${g.meals_needed} meals)`}
              onPress={() => void confirmThen(
                `Unlink ${g.name}?`,
                `Remove ${g.name} (${g.meals_needed} meals) from this `
                + `grouped Sunday? ${g.name} will need a family again `
                + `and the organizer will be notified. Meals removed: `
                + `${g.meals_needed}. New total to cook: `
                + `${totalMeals - g.meals_needed} meals.`,
                `Unlink ${g.name}`,
                () => api.unlinkLinkedShift(g.shift_id),
                `${g.name} unlinked (${g.meals_needed} meals removed). `
                + `It now needs a family; new total to cook is `
                + `${totalMeals - g.meals_needed} meals.`)} />
          )) : null}
      </>) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip selected label={!isPast
          && ['open', 'unassigned', 'assigned', 'confirmed'].includes(stage)
          ? s.cook_family && !s.delivery_family
            ? 'Cook confirmed · Driver needed'
            : s.delivery_family && !s.cook_family
              ? 'Driver confirmed · Cook needed'
              : s.cook_family && s.delivery_family
                ? 'Confirmed' : 'Needs a family'
          : s.lifecycle_label ?? statusLabel(stage)} />
        {offer?.status === 'offered' ? <Chip label="Waiting for your reply" /> : null}
        {application?.status === 'pending'
          ? <Chip label="You asked — waiting for organizer" /> : null}
        {party?.my_join_status
          ? <Chip label={`Cook-together: ${statusLabel(party.my_join_status)}`} /> : null}
        {replacement?.status === 'open'
          ? <Chip label={replacement.is_mine
            ? 'Looking for a substitute' : 'Substitute needed'} /> : null}
        {canManage && (s.pending_applications ?? 0) > 0
          ? <Chip label={`${s.pending_applications} ${plural(s.pending_applications!, 'family', 'families')} asked`} /> : null}
        {replacement?.status === 'claimed'
          ? <Chip label={replacement.is_claimed_by_me
            && !replacementClaimed
            ? 'You offered — waiting for confirm'
            : 'Substitute found — confirm'} /> : null}
      </View>
      {s.cook_family ? (
        <Text style={typography.small}>
          Menu: {s.menu_names?.length ? s.menu_names.join(', ') : 'host to choose'}
        </Text>
      ) : null}
      {s.delivery_details && (isDelivery || isHost || canManage) ? (
        <View style={{ gap: 2 }}>
          <Text style={typography.small}>
            Pickup: {s.delivery_details.pickup.address
              ?? `host family's place${s.delivery_details.pickup.city ? ` in ${s.delivery_details.pickup.city}` : ''}`}
            {s.delivery_details.pickup.time
              ? ` · ${formatTime(s.delivery_details.pickup.time)}` : ''}
            {s.delivery_details.pickup.host_family
              ? ` · ${displayName(s.delivery_details.pickup.host_family, 'host family')}` : ''}
            {s.delivery_details.pickup.host_contact
              ? ` · ${s.delivery_details.pickup.host_contact.name} ${s.delivery_details.pickup.host_contact.phone}`
              : ''}
          </Text>
          {s.delivery_details.dropoffs.map((d) => (
            <Text key={d.shelter_id} style={typography.small}>
              Drop off {d.name}: {d.address || [d.area, d.city].filter(Boolean).join(', ')}
              {` · ${d.meals_needed} meals`}
              {d.contact_name ? ` · ${d.contact_name}` : ''}
              {d.contact_phone ? ` ${d.contact_phone}` : ''}
            </Text>
          ))}
        </View>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {hostSubmit ? (<>
        <Text style={typography.small}>
          Ready to confirm: {attendees || 'who attended to add'} ·{' '}
          {meal || 'meal to add'}
          {meals ? ` · ${meals} meals` : ''}
          {s.photo_count ? ` · ${s.photo_count} pic${s.photo_count === 1 ? '' : 's'} added` : ' · no pics yet'}.
          {prefillSource ? ` ${prefillSource}` : ''}
        </Text>
        <TextLink
          title={hostFormOpen || placeholderFamily
            ? 'Hide host details' : 'Check / edit who attended, meal and meals'}
          onPress={() => setHostFormOpen(!hostFormOpen)} />
        {hostFormOpen || placeholderFamily ? (<>
          <Text style={typography.small}>
            Prefilled from your family, menu and this Sunday — correct
            anything, add pics, then confirm.
          </Text>
          {placeholderFamily ? (<>
            <Notice message="Add the host family's real name, so the thank-you post does not say 'My family'." tone="error" />
            <TextField label="Host family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family" />
          </>) : null}
          <TextField label="Who attended" value={attendees}
            onChangeText={(v) => { edited.current.attendees = true; setAttendees(v); }} placeholder="Names of everyone who cooked" />
          <TextField label="Meal prepared" value={meal}
            onChangeText={(v) => { edited.current.meal = true; setMeal(v); }} placeholder="e.g. Rajma, rice and salad" />
          <TextField label="Number of meals" value={meals}
            onChangeText={(v) => { edited.current.meals = true; setMeals(v); }} keyboardType="numeric" />
        </>) : null}
      </>) : null}
      {canAsk && !canManage && openRoles.length > 1 ? (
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
      {offer?.status === 'offered' && actions.ask ? (
        <TextLink danger title="We can't this Sunday" disabled={busy}
          onPress={() => void confirmThen("We can't this Sunday?",
            'We will offer this Sunday to another family and show you other Sundays to choose from.',
            "We can't", () => api.declineOffer(offer.id),
            'No problem. We will offer this Sunday to another family.')} />
      ) : null}
      {alternates.length && offer && actions.ask ? (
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
      {/* Upload pics is a main job after serving, not a detail:
          surface it on the card, not behind the Details toggle. */}
      {(isHost || canManage) && actions.uploadPics ? (
        <TextLink title={`Upload pics${s.photo_count ? ` (${s.photo_count} added)` : ''}`}
          onPress={() => navigation.navigate('PhotoUpload',
            { shiftId: s.id, partyId: s.party_id ?? undefined })} />
      ) : null}
      <TextLink title={detailOpen ? 'Hide details' : 'Details · cook together · menu · substitute'}
        onPress={() => setDetailOpen(!detailOpen)} />
      {detailOpen ? (
        <View style={{ gap: 4 }}>
          {party ? (<>
            <Text style={typography.small}>
              Cook together with {displayName(party.host_family?.name, 'the host family')}
              {party.area ? ` · ${party.area}` : ''}
              {party.address ? ` · ${party.address}`
                : ' · address shared after the host family accepts you.'}
            </Text>
            <TextLink title="Invite card and who asked to join"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: party.id })} />
            {party && !party.my_join_status && !isHost && isPast ? (
              <Text style={typography.small}>
                This cook-together Sunday has passed, so asking to join is closed.
              </Text>
            ) : party && !party.my_join_status && !isHost
              && spotsLeft !== undefined && spotsLeft <= 0 ? (
              <Text style={typography.small}>
                This cook-together is full — no guest spots are open.
              </Text>
            ) : null}
            {canJoinParty && (canManage || canAsk) ? (
              <GuestAskForm party={party} onDone={onDone} />
            ) : null}
            {party.my_join_status ? (
              <GuestAskForm party={party} onDone={onDone} />
            ) : null}
          </>) : isHost && !isPast ? (
            <Text style={typography.small}>
              Invite other families to cook together from your invite
              card once it appears here.
            </Text>
          ) : null}
          {(isHost || canManage) && s.cook_family && actions.menu ? (
            <TextLink title={s.menu_names?.length ? 'Change menu' : 'Choose menu'}
              onPress={() => navigation.navigate('MenuPartyCard',
                { shiftId: s.id })} />
          ) : null}
          {offer?.status === 'accepted' && !replacement && actions.substitute ? (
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
          {(replacement?.is_mine || replacement?.can_coordinate_shelter)
            && replacement.status !== 'confirmed' ? (
            <TextLink title={replacement.is_mine
              ? 'Cancel — we can serve after all'
              : 'Cancel substitute request'} disabled={busy}
              onPress={() => void confirmThen('Cancel looking for a substitute?',
                replacement.is_mine
                  ? 'Your family keeps this Sunday.'
                  : 'The family who asked keeps this Sunday.',
                replacement.is_mine ? 'Keep our Sunday' : 'Cancel request',
                () => api.cancelReplacement(replacement.id),
                replacement.is_mine
                  ? 'Cancelled. Your family keeps this Sunday.'
                  : 'Substitute request cancelled.')} />
          ) : null}
          {canAsk && canManage && chosenAskRole ? (<>
            <Text style={typography.small}>Your family can also ask:</Text>
            {openRoles.length > 1 ? (
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {openRoles.map((role) => (
                  <Chip key={role} selected={chosenAskRole === role}
                    label={role === 'cook_delivery' ? 'Cook + deliver'
                      : role === 'cook' ? 'Cook' : 'Deliver'}
                    onPress={() => setAskRole(role)} />
                ))}
              </View>
            ) : null}
            <TextLink disabled={busy}
              title={`We can ${chosenAskRole === 'cook_delivery' ? 'cook and deliver' : chosenAskRole === 'cook' ? 'cook' : 'deliver'} this Sunday`}
              onPress={() => void confirmServe(chosenAskRole, 'ask')} />
          </>) : null}
          {canManage ? (
            <TextLink title="Assign / manage this Sunday"
              onPress={() => navigation.navigate('ShiftManage',
                { shiftId: s.id })} />
          ) : null}
          {readyManage ? (
            <Text style={typography.small}>
              Caption and pics are in Thank-you posts, one place to
              copy, post and mark completed.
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
        {party.title ?? displayName(party.host_family?.name, 'Cook together')}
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
        && String(party.date ?? '') < localTodayISO() ? (
        <Notice message="This cook-together Sunday has passed, so asking to join is closed." />
      ) : isVolunteer && !party.my_join_status && !party.invite_card?.is_host
        && spotsLeft !== undefined && spotsLeft <= 0 ? (
        <Notice message="This cook-together is full — no guest spots are open." />
      ) : isVolunteer && !party.my_join_status && !party.invite_card?.is_host
        && (spotsLeft === undefined || spotsLeft > 0) ? (
        <GuestAskForm party={party} onDone={onDone} />
      ) : party.my_join_status ? (
        <GuestAskForm party={party} onDone={onDone} />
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
    shelterId?: string; resetAt?: number } };
}) {
  const navigation = useNav();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer,
    isOrganizer, organizerShelterIds,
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
    const replacements = [
      ...pick<Replacement[]>(3, []), ...pick<Replacement[]>(4, [])];
    // A live substitute request must land in Needs action even
    // when its Sunday is outside the list window / first page
    // (the shelter filter is client-side, so it cannot rescue a
    // Sunday that was never fetched). Fetch those few Sundays
    // directly — the primary card, if the request is on a linked
    // shelter — and merge them in.
    const loaded = new Set(shifts.map((s) => String(s.id)));
    const missing = [...new Set(replacements
      .map((r) => String(r.primary_shift_id ?? r.shift))
      .filter((id) => !loaded.has(id)))];
    const fetched = missing.length
      ? (await Promise.allSettled(missing.map((id) => api.shift(id))))
        .filter((r): r is PromiseFulfilledResult<Shift> =>
          r.status === 'fulfilled')
        .map((r) => r.value)
      : [];
    return {
      shifts: [...shifts, ...fetched],
      // Server-list count only, for the load-later offset: the
      // directly fetched substitute Sundays are not a list page.
      listedShiftCount: shifts.length,
      parties: pick<Party[]>(0, []),
      offers: pick<Offer[]>(1, []),
      applications: pick<ShiftApplication[]>(2, []),
      replacements,
      deliveryRuns: pick<DeliveryRun[]>(5, []),
      family: pick(6, undefined as Awaited<ReturnType<typeof api.myFamily>> | undefined),
    };
  }, [slug, hasFamily]);
  const [filter, setFilter] = useState<SundayFilter>(route?.params?.filter ?? 'open');
  // Until the user picks a view themselves, Needs action only
  // leads when it is populated; otherwise Open leads (#14).
  const [filterTouched, setFilterTouched] = useState(
    Boolean(route?.params?.filter));
  const pickFilter = (f: SundayFilter) => {
    setFilterTouched(true); setFilter(f);
  };
  const [role, setRole] = useState<SundayRoleFilter>(route?.params?.role ?? 'all');
  const [shelterId, setShelterId] = useState<string>(route?.params?.shelterId ?? 'all');
  // Role + shelter filters collapse behind one toggle so the first
  // screen is Sundays, not ~25 chips. Active choices stay visible
  // in the toggle label while collapsed.
  const [moreFiltersOpen, setMoreFiltersOpen] = useState(false);
  // Render in pages of 30; fetch the next server page (200) only
  // when the organizer pages past what is loaded, so weeks 9-12
  // are reachable without one huge response.
  const [showCount, setShowCount] = useState(30);
  const [extraShifts, setExtraShifts] = useState<Shift[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | undefined>();
  const [serverExhausted, setServerExhausted] = useState(false);
  useEffect(() => {
    // A shortcut that names a view is a fresh entry: filters it
    // does not name reset instead of silently retaining a shelter
    // or role filter from an earlier visit (#15).
    if (route?.params?.filter) {
      setFilter(route.params.filter);
      setFilterTouched(true);
      setRole(route.params.role ?? 'all');
      setShelterId(route.params.shelterId ?? 'all');
    } else {
      if (route?.params?.role) setRole(route.params.role);
      if (route?.params?.shelterId) setShelterId(route.params.shelterId);
    }
  }, [route?.params?.filter, route?.params?.role, route?.params?.shelterId, route?.params?.resetAt]);

  const canManage = (id?: string | number) => isSupervisor
    || (id !== undefined && (coordinatorShelterIds.includes(String(id))
      || organizerShelterIds.includes(String(id))));
  const organizer = isOrganizer || isSupervisor || isCoordinator;
  const today = localTodayISO();
  const data = bundle.data;
  // One card per grouped Sunday: linked shifts never list separately
  // (counts below are over primaries, so filters stay truthful).
  const fetchedCount = (data?.listedShiftCount
    ?? (data?.shifts ?? []).length) + extraShifts.length;
  const sorted = [...new Map(
    [...(data?.shifts ?? []), ...extraShifts]
      .map((s) => [String(s.id), s] as const)).values()]
    .filter((s) => !s.primary_shift_id && !s.is_linked)
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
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
  // Keyed by the primary card (a request on a linked shelter folds
  // onto it). One card shows one request: the one this viewer can
  // act on wins — claimed awaiting my confirm, then my own open
  // request / one I organize, then an open request I could claim,
  // then a claim I am waiting on — never whichever came last.
  const replacementRank = (r: Replacement) => (
    r.status === 'claimed' && r.can_confirm ? 0
      : r.status === 'open' && (r.is_mine || r.can_coordinate_shelter) ? 1
        : r.status === 'open' && isVolunteer && !r.is_mine ? 2
          : r.status === 'claimed' && r.is_claimed_by_me ? 3 : 4);
  const replacementByShift = new Map<string, Replacement>();
  for (const r of data?.replacements ?? []) {
    const key = String(r.primary_shift_id ?? r.shift);
    const current = replacementByShift.get(key);
    if (!current || replacementRank(r) < replacementRank(current)) {
      replacementByShift.set(key, r);
    }
  }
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
    // Primary key first; linked-shift key is the fallback for a
    // backend that does not send primary_shift_id yet.
    replacement: replacementByShift.get(String(s.id))
      ?? (s.linked_shifts ?? []).map(
        (g) => replacementByShift.get(String(g.shift_id)))
        .find(Boolean),
    deliveryRun: deliveryByShift.get(String(s.id)),
  });
  // Organizer of the primary or of any linked shelter in the group.
  const canManageAny = (s: Shift) => canManage(s.shelter?.id)
    || (s.linked_shifts ?? []).some((g) => canManage(g.shelter_id));
  const needsAction = (s: Shift) => {
    const actions = sundayActions(stageOf(s), String(s.date),
    localTodayISO(), Boolean(s.cook_family));
  const stage = actions.stage;
    const ex = extrasFor(s);
    if (stage === 'waiting_for_pics' && (mine(s) || canManage(s.shelter?.id))) return true;
    if (stage === 'ready_for_post' && canManage(s.shelter?.id)) return true;
    if (String(s.date) < today || stage === 'completed' || stage === 'cancelled') return false;
    if (ex.offer?.status === 'offered') return true;
    // Open substitute request: Needs action for the family who
    // asked, for the organizer (even one who does not volunteer
    // and so cannot claim it), and for volunteer families who
    // could take it. Claimed: for whoever confirms it, and for
    // the claiming family waiting on that confirm.
    if (ex.replacement?.status === 'open'
      && (ex.replacement.is_mine
        || ex.replacement.can_coordinate_shelter
        || canManageAny(s)
        || (isVolunteer && !ex.replacement.is_mine))) return true;
    if (ex.replacement?.status === 'claimed'
      && (ex.replacement.can_confirm
        || ex.replacement.is_mine
        || ex.replacement.is_claimed_by_me)) return true;
    if (organizer && canManage(s.shelter?.id)
      && (s.pending_applications ?? 0) > 0) return true;
    if (organizer && canManage(s.shelter?.id)
      && (stage === 'unassigned' || !s.cook_family || !s.delivery_family)) return true;
    return mine(s);
  };
  const isMineState = (s: Shift) => mine(s)
    || Boolean(extrasFor(s).application)
    || extrasFor(s).offer?.status === 'offered'
    || Boolean(extrasFor(s).replacement?.is_mine)
    || Boolean(extrasFor(s).replacement?.is_claimed_by_me);
  const matchesStateFor = (s: Shift, f: SundayFilter) => {
    const actions = sundayActions(stageOf(s), String(s.date),
    localTodayISO(), Boolean(s.cook_family));
  const stage = actions.stage;
    switch (f) {
      case 'needs': return needsAction(s);
      case 'mine': return isMineState(s);
      case 'open': return String(s.date) >= today
        && stage !== 'completed' && stage !== 'cancelled'
        && (!s.cook_family || !s.delivery_family
          || extrasFor(s).replacement?.status === 'open');
      case 'cook': return Boolean(s.party_id || extrasFor(s).party);
      case 'upcoming': return String(s.date) >= today && stage !== 'cancelled';
      default: return true;
    }
  };
  const matchesRoleFor = (s: Shift, f: SundayFilter) => {
    if (role === 'all') return true;
    if (role === 'together') {
      return f !== 'cook' || Boolean(s.party_id || extrasFor(s).party);
    }
    // A live substitute request for this role stays visible under
    // the role filter (the slot looks filled — that family is the
    // one asking to be replaced).
    const replacement = extrasFor(s).replacement;
    if (replacement && (replacement.status === 'open'
      || replacement.status === 'claimed')
      && (replacement.role === 'cook_delivery'
        || replacement.role === role)) return true;
    if (role === 'cook') return mine(s)
      ? String(user?.family_id) === String(s.cook_family?.id ?? '')
      : !s.cook_family || canManage(s.shelter?.id);
    return mine(s)
      ? String(user?.family_id) === String(s.delivery_family?.id ?? '')
      : !s.delivery_family || canManage(s.shelter?.id);
  };
  const shelters = [...new Map(sorted.flatMap((s) => [
    ...(s.shelter?.name
      ? [[String(s.shelter.id ?? s.shelter.name), s.shelter.name] as const]
      : []),
    ...(s.linked_shifts ?? []).map(
      (g) => [String(g.shelter_id), g.name] as const),
  ])).entries()];
  const matchesShelter = (s: Shift) => shelterId === 'all'
    || String(s.shelter?.id ?? s.shelter?.name) === shelterId
    || (s.linked_shifts ?? []).some(
      (g) => String(g.shelter_id) === shelterId)
    // The substitute request's own shelter, in case it is the
    // linked one the organizer filtered to.
    || String(extrasFor(s).replacement?.shelter?.id ?? '') === shelterId;
  const visible = sorted.filter((s) => matchesStateFor(s, filter)
    && matchesRoleFor(s, filter)
    && matchesShelter(s))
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
  // Party-only cards honour the shelter filter too (they used to
  // ignore it and bury the selected shelter's own Sundays).
  const partyMatchesShelter = (p: Party) => shelterId === 'all'
    || String(p.invite_card?.shelter?.id ?? '') === shelterId
    || p.invite_card?.shelter?.name === shelterId
    || (p.linked_shifts ?? p.group_shelters ?? []).some(
      (g) => String(g.shelter_id) === shelterId || g.name === shelterId);
  const partyVisibleFor = (f: SundayFilter) => {
    if (role !== 'all' && role !== 'together') return [];
    return partyOnly.filter((p) => {
      if (String(p.date ?? '') < today || !partyMatchesShelter(p)) {
        return false;
      }
      // Party-only cards: All and Cook together always; Mine only
      // when it is ours; Needs action only when waiting on us.
      if (f === 'all' || f === 'cook') return true;
      if (f === 'mine') return Boolean(p.my_join_status
        || p.invite_card?.is_host);
      if (f === 'needs') return p.my_join_status === 'pending'
        || Boolean(p.invite_card?.is_host);
      return false;
    });
  };
  const visibleParties = partyVisibleFor(filter);
  // Counts are under the active role + shelter filters, so a chip
  // never promises Sundays the filtered list will not show.
  const countFor = (f: SundayFilter) => sorted.filter(
    (s) => matchesStateFor(s, f) && matchesRoleFor(s, f)
      && matchesShelter(s)).length + partyVisibleFor(f).length;
  const memberNames = (data?.family?.members ?? [])
    .map((m) => m.name).filter(Boolean);
  const needsCount = bundle.loading ? undefined : countFor('needs');
  useEffect(() => {
    if (filterTouched || needsCount === undefined) return;
    setFilter(needsCount > 0 ? 'needs' : 'open');
  }, [filterTouched, needsCount]);
  // Loading counts are unknown, not zero (#14).
  const countLabel = (f: SundayFilter) =>
    bundle.loading ? '…' : String(countFor(f));

  return (
    <Screen>
      <Text style={typography.title}>Sundays</Text>
      <Text style={typography.small}>
        {currentProgram?.brand_name ?? currentProgram?.name} · {organizerLabel(currentProgram)}.
        One list for serving, cooking together, substitutes and delivery.
        Fair turns: every family is offered 2 to 3 Sundays a year.
      </Text>
      <FilterRow value={filter} onChange={pickFilter} options={[
        ['needs', `Needs action (${countLabel('needs')})`],
        ['mine', `Mine (${countLabel('mine')})`],
        ['open', `Open (${countLabel('open')})`],
        ['cook', `Cook together (${countLabel('cook')})`],
        ['upcoming', `Upcoming (${countLabel('upcoming')})`],
        ['all', `All (${countLabel('all')})`],
      ]} />
      <TextLink
        title={`${moreFiltersOpen ? 'Hide' : 'More'} filters`
          + `${role !== 'all' ? ` · ${role === 'cook' ? 'Cooking' : role === 'delivery' ? 'Delivering' : 'Cook together'}` : ''}`
          + `${shelterId !== 'all'
            ? ` · ${shelters.find(([id]) => id === shelterId)?.[1] ?? 'one shelter'}`
            : ''}`}
        onPress={() => setMoreFiltersOpen(!moreFiltersOpen)} />
      {role !== 'all' || shelterId !== 'all' ? (
        <TextLink
          title={'Showing only: '
            + [role !== 'all'
              ? (role === 'cook' ? 'Cooking'
                : role === 'delivery' ? 'Delivering' : 'Cook together')
              : '',
              shelterId !== 'all'
                ? shelters.find(([id]) => id === shelterId)?.[1]
                  ?? 'one shelter' : '']
              .filter(Boolean).join(' · ')
            + ' — Clear filters'}
          onPress={() => { setRole('all'); setShelterId('all'); }} />
      ) : null}
      {moreFiltersOpen ? (<>
        <FilterRow value={role} onChange={setRole} options={[
          ['all', 'All roles'], ['cook', 'Cooking'],
          ['delivery', 'Delivering'], ['together', 'Cook together'],
        ]} />
        {shelters.length > 1 ? (
          <FilterRow value={shelterId} onChange={setShelterId} options={[
            ['all', 'All shelters'], ...shelters,
          ]} />
        ) : null}
      </>) : null}
      {bundle.loading ? <Loading />
        : bundle.error ? <ErrorState message={bundle.error} onRetry={bundle.reload} />
        : visible.length === 0 && visibleParties.length === 0
          ? (organizer && !isVolunteer ? (
            <EmptyState
              title={filter === 'needs' ? 'Nothing needs you right now'
                : filter === 'open' ? 'No open Sundays right now'
                : filter === 'cook' ? 'No cook-together Sundays here'
                : 'No Sundays match these filters'}
              message={filter === 'needs'
                ? 'Every Sunday here has a family, or is waiting on '
                  + 'someone else. Check Manage for asks to serve, '
                  + 'thank-you posts and shelter setup.'
                : filter === 'open'
                  ? 'Every published Sunday has a family. Add more '
                    + 'Sundays from Manage shelter, or clear the '
                    + 'role/shelter filters above.'
                  : 'Try another filter above, or open Manage to add '
                    + 'Sundays and shelters.'}
              actionTitle={filter === 'needs' || filter === 'open'
                ? 'Open Manage' : 'See Sundays that need action'}
              onAction={() => (filter === 'needs' || filter === 'open'
                ? navigation.navigate('Tabs', { screen: 'Manage' })
                : pickFilter('needs'))} />
          ) : (
            <EmptyState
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
                : pickFilter('open'))} />
          ))
          : (<>
              {filter === 'needs' && !organizer ? (<>
                {visible.some((s) => !extrasFor(s).replacement
                  || extrasFor(s).replacement?.is_mine) ? (
                  <Text style={typography.heading}>Waiting for you</Text>
                ) : null}
                {visible.slice(0, showCount)
                  .filter((s) => !extrasFor(s).replacement
                    || extrasFor(s).replacement?.is_mine)
                  .map((s) => (
                    <SundayCard key={String(s.id)} s={s}
                      extras={extrasFor(s)}
                      canManage={canManage(s.shelter?.id)}
                      canManageShelter={canManage}
                      isHost={Boolean(user?.family_id && s.cook_family?.id
                        && String(user.family_id) === String(s.cook_family.id))}
                      isDelivery={Boolean(user?.family_id && s.delivery_family?.id
                        && String(user.family_id) === String(s.delivery_family.id))}
                      isVolunteer={isVolunteer} memberNames={memberNames}
                      myFamilyName={data?.family?.name}
                      onDone={bundle.reload} />
                  ))}
                {visible.some((s) => extrasFor(s).replacement
                  && !extrasFor(s).replacement?.is_mine) ? (
                  <Text style={typography.heading}>Substitutes</Text>
                ) : null}
                {visible.slice(0, showCount)
                  .filter((s) => extrasFor(s).replacement
                    && !extrasFor(s).replacement?.is_mine)
                  .map((s) => (
                    <SundayCard key={String(s.id)} s={s}
                      extras={extrasFor(s)}
                      canManage={canManage(s.shelter?.id)}
                      canManageShelter={canManage}
                      isHost={Boolean(user?.family_id && s.cook_family?.id
                        && String(user.family_id) === String(s.cook_family.id))}
                      isDelivery={Boolean(user?.family_id && s.delivery_family?.id
                        && String(user.family_id) === String(s.delivery_family.id))}
                      isVolunteer={isVolunteer} memberNames={memberNames}
                      myFamilyName={data?.family?.name}
                      onDone={bundle.reload} />
                  ))}
              </>) : visible.slice(0, showCount).map((s) => (
                <SundayCard key={String(s.id)} s={s} extras={extrasFor(s)}
                  canManage={canManage(s.shelter?.id)}
                  canManageShelter={canManage}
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
              {moreError ? <Notice message={moreError} tone="error" /> : null}
              {visible.length > showCount
                || (!serverExhausted && fetchedCount >= 200) ? (
                <Button variant="secondary" loading={loadingMore}
                  title={visible.length > showCount
                    ? `Show more Sundays (${visible.length - showCount} more loaded)`
                    : 'Load later Sundays'}
                  onPress={() => void (async () => {
                    if (visible.length > showCount) {
                      setShowCount(showCount + 30);
                      return;
                    }
                    setLoadingMore(true); setMoreError(undefined);
                    try {
                      const page = await api.shifts(slug, {
                        limit: 200, offset: fetchedCount,
                      });
                      if (page.length < 200) setServerExhausted(true);
                      setExtraShifts((cur) => [...cur, ...page]);
                      setShowCount(showCount + 30);
                    } catch (e) {
                      setMoreError(e instanceof Error ? e.message
                        : 'Could not load later Sundays.');
                    } finally { setLoadingMore(false); }
                  })()} />
              ) : null}
            </>)}
      <TextLink title="Join a shelter waitlist"
        onPress={() => navigation.navigate('Waitlist')} />
      <TextLink title="Refresh" onPress={bundle.reload} />
    </Screen>
  );
}

export function WaitlistScreen({ route }: {
  route?: { params?: { organizer?: boolean; shelterId?: string } };
} = {}) {
  const organizerMode = Boolean(route?.params?.organizer);
  const { shelters, offline, loading: sheltersLoading } = useShelters();
  const { data, error, loading, reload } = useAsync(
    () => (organizerMode ? api.organizerWaitlist() : api.waitlist()),
    [organizerMode]);
  const visibleEntries = (data ?? []).filter((w) =>
    !route?.params?.shelterId
    || String(w.shelter ?? '') === String(route.params.shelterId)
    || !w.shelter);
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
        {organizerMode
          ? 'Families waiting for a Sunday. Offer the next open Sunday to the family at the top, or any family here.'
          : 'No Sunday open in the next 3 months? Join the waitlist, or cook together with another family instead. Either way your family stays in the rotation, and we will message you when a Sunday opens.'}
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {actionError ? <Notice message={actionError} tone="error" /> : null}
      {loading ? <Loading /> : error ? <ErrorState message={error} onRetry={reload} />
        : visibleEntries.length === 0
          ? <EmptyState title={organizerMode ? 'Nobody is waiting' : 'Not on a waitlist'}
              message={organizerMode
                ? 'Families who join a shelter waitlist appear here.'
                : 'Next: pick a shelter below, then Join waitlist.'} />
          : visibleEntries.map((w) => (
              <Card key={String(w.id)}>
                <Text style={typography.body}>
                  {organizerMode && w.family?.name
                    ? `${displayName(w.family.name, 'Family')} · `
                    : ''}{w.shelter_name ?? 'Shelter'} waitlist
                </Text>
                {organizerMode && w.status === 'waiting' ? (
                  <Button title="Offer next open Sunday" variant="secondary"
                    loading={busy}
                    onPress={() => void (async () => {
                      setBusy(true); setActionError(undefined);
                      try {
                        const result = await api.waitlistOfferNext(w.id);
                        setNotice(result.detail
                          ?? 'Offered the next open Sunday.');
                        await reload();
                      } catch (e) {
                        setActionError(e instanceof Error ? e.message
                          : 'Could not offer a Sunday.');
                      } finally { setBusy(false); }
                    })()} />
                ) : null}
                {w.position ? <Text style={typography.small}>Number {w.position} in line</Text> : null}
                {w.status ? <Chip label={statusLabel(w.status)} /> : null}
                {w.is_mine !== false
                  && (w.status === 'waiting' || w.status === 'offered') ? (
                  <Button title="Leave waitlist" variant="ghost" loading={busy}
                    onPress={() => void leave(w.id, w.shelter_name)} />
                ) : null}
              </Card>))}
      {organizerMode ? null : (<>
        {sheltersLoading ? <Loading /> : (
          <ShelterPicker shelters={shelters} selectedId={shelter?.id} onSelect={setShelter} offlineNote={offline} />
        )}
        <Button title="Join waitlist" onPress={join} loading={busy} />
      </>)}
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
  const [newServes, setNewServes] = useState('');
  const [customServes, setCustomServes] = useState('');
  const [menuQuery, setMenuQuery] = useState('');
  const [menuCategory, setMenuCategory] = useState('all');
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
    if (!(Number(newServes) > 0)) {
      setError('How many meals does it serve each time you make it? This is required.');
      return;
    }
    setAdding(true); setError(undefined); setNotice(undefined);
    try {
      const item = await api.createMenuItem({
        name: newName.trim(), category: newCategory,
        description: newDescription.trim() || undefined, shift_id: shiftId,
        serves: Number(newServes),
        prep_time_minutes: Number(newPrepTime) || undefined,
        ingredients: newIngredients.trim() || undefined,
        supplies: newSupplies.trim() || undefined,
        prep_steps: newPrepSteps.trim() || undefined,
      });
      setSelected([...new Set([...current, String(item.id)])]);
      setNewName(''); setNewDescription(''); setNewIngredients('');
      setNewSupplies(''); setNewPrepSteps(''); setNewPrepTime('');
      setShowAdd(false);
      setNotice(`Added “${item.name}” to the menu list and selected it for this Sunday. Tap Save to confirm.`);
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
    if (custom.trim() && !(Number(customServes) > 0)) {
      setError('How many meals does your menu serve each time? This is required.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const saved = await api.setSundayMenu(shiftId, {
        menu_item_ids: current, custom_menu: custom.trim() || undefined,
        custom_serves: custom.trim() ? Number(customServes) : undefined,
      });
      setSelected((saved.menu_items ?? []).map(String));
      setCustom('');
      setNotice(`Menu saved: ${(saved.menu_names ?? []).join(', ')}. It now shows on your Sunday and invite card.`);
      await shift.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the menu.');
    } finally { setBusy(false); }
  };
  const menuCategories = ['all', ...new Set(
    (menus.data ?? []).map((m) => m.category ?? 'main'))];
  const visibleMenus = (menus.data ?? []).filter((m) =>
    (menuCategory === 'all' || (m.category ?? 'main') === menuCategory)
    && (!menuQuery.trim()
      || (m.name ?? '').toLowerCase().includes(menuQuery.trim().toLowerCase())
      || (m.description ?? '').toLowerCase()
        .includes(menuQuery.trim().toLowerCase())));
  const selectedCount = current.length + (custom.trim() ? 1 : 0);
  return (
    <Screen footer={(
      <Button title={`Save · ${selectedCount} selected`} loading={busy}
        disabled={!selectedCount}
        onPress={() => void save()} />
    )}>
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
      {shift.data?.supplies_checklist?.length && shiftId ? (
        <SuppliesChecklist lines={shift.data.supplies_checklist}
          onToggle={(key, checked) => {
            void api.setSupplyCheck(shiftId, key, checked)
              .then(() => shift.reload())
              .catch((e) => setError(
                e instanceof Error ? e.message : 'Could not save that tick.'));
          }} />
      ) : null}
      <TextField label="Search menu" value={menuQuery}
        onChangeText={setMenuQuery} placeholder="e.g. rajma, salad, pizza" />
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {menuCategories.map((c) => (
          <Chip key={c} selected={menuCategory === c}
            label={c === 'all' ? 'All' : c.replace(/^./, (x) => x.toUpperCase())}
            onPress={() => setMenuCategory(c)} />
        ))}
      </View>
      {menus.loading || shift.loading ? <Loading />
        : menus.error ? <ErrorState message={menus.error} onRetry={menus.reload} />
        : visibleMenus.length === 0
          ? <EmptyState title="No menu items match"
              message="Try another search, or write your own menu below, then Save." />
          : visibleMenus.map((m) => (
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
            Saved to the menu list for everyone to reuse.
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
          <TextField label="Serves about how many meals each time? (required)"
            value={newServes}
            onChangeText={setNewServes} keyboardType="numeric"
            hint="Quantities below are for making it once; the app scales them to the Sunday's meals." />
          <TextField label="Prep time in minutes (optional)" value={newPrepTime}
            onChangeText={setNewPrepTime} keyboardType="numeric" />
          <TextField label="Ingredients (optional)" value={newIngredients}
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
      {custom.trim() ? (
        <TextField label="Serves about how many meals each time? (required)"
          value={customServes} onChangeText={setCustomServes}
          keyboardType="numeric" />
      ) : null}
      {/* Feedback at the button too: the top notice is off-screen
          after scrolling the long menu library to Save. */}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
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
  const whatsapp = useAsync(
    () => (slug && hasFamily
      ? api.myWhatsAppMessages(slug) : Promise.resolve(undefined)),
    [slug, hasFamily]);
  // Returning from My shelters must show the shelter just joined.
  const mappingsLoaded = useRef(false);
  useEffect(() => {
    if (mappings.data) mappingsLoaded.current = true;
  }, [mappings.data]);
  useFocusEffect(useCallback(() => {
    if (mappingsLoaded.current) void mappings.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, isVolunteer]));
  const joined = (mappings.data ?? []).filter((m) => m.joined ?? m.is_active);
  const mainMapping = joined.find(
    (m) => m.is_main_shelter || m.is_main || m.main_shelter);
  const totals = history.data?.totals;
  const recent = groupOffers((history.data?.programs ?? [])
    .flatMap((p) => p.past_shifts)).slice(0, 3);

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
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`Edit ${family.data?.name ?? 'family'} profile`}
                      onPress={() => navigation.navigate('FamilyProfile')}>
                      <Text style={typography.body}>
                        {family.data?.name ?? 'Family'} — Edit ›
                        {family.data?.members?.length
                          ? ` · ${family.data.members.length} ${plural(family.data.members.length, 'member', 'members')}` : ''}
                      </Text>
                    </Pressable>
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
                {' Add your family to volunteer.'}
              </Text>
            )}
          {hasFamily ? (
            <ListRow title="WhatsApp messages"
              subtitle={whatsapp.loading ? 'Loading…'
                : whatsapp.error ? "Couldn't load. Tap to check in family profile."
                : whatsapp.data?.enabled
                  ? 'On. Sign-in codes always arrive.'
                  : 'Off. Sign-in codes still arrive.'}
              onPress={() => navigation.navigate('FamilyProfile')} />
          ) : null}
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
        <>
          <Card>
            <Text style={typography.heading}>Shelters</Text>
            {!isVolunteer ? (
              <Text style={typography.small}>
                Add your family as volunteers first, then join
                shelters to serve at.
              </Text>
            ) : mappings.loading ? <Loading />
              : mappings.error
                ? <Text style={typography.small}>{mappings.error}</Text>
                : joined.length === 0
                  ? <Text style={typography.small}>
                      No shelter joined yet. Join one to serve
                      there, or pick an open Sunday yourself. An
                      organizer sets your main shelter; your
                      family turns auto-scheduling on or off.
                    </Text>
                  : joined.map((m) => (
                    <ListRow key={String(m.id)} title={m.shelter_name}
                      onPress={() => navigation.navigate('Tabs', {
                        screen: 'Shifts',
                        params: { filter: 'upcoming',
                          shelterId: String(m.shelter_id) },
                      })}
                      subtitle={[m.shelter_city, m.shelter_area]
                        .filter(Boolean).join(' · ')
                        + ((m.is_main_shelter || m.is_main
                            || m.main_shelter)
                          ? ' · main shelter (set by an organizer)'
                          : '')} />
                  ))}
            <Button title={joined.length
                ? 'Join or leave shelters' : 'Join a shelter'}
              onPress={() => navigation.navigate(
                isVolunteer ? 'MyShelters' : 'JoinProgram')} />
            <TextLink title="Shelter waitlist"
              onPress={() => navigation.navigate('Waitlist')} />
          </Card>
          {isVolunteer ? (
            <AutoSchedulingStatusCard
              info={family.data?.auto_scheduling}
              mainShelterName={mainMapping?.shelter_name
                ?? mainShelterOf(family.data?.auto_scheduling,
                  family.data).name}
              joinedShelterNames={joined.map((m) => m.shelter_name)}
              lastCookingPartyDate={lastSuccessfulCookingPartyDate({
                serviceRecords: (history.data?.programs ?? [])
                  .flatMap((entry) => entry.service_records),
                pastOffers: (history.data?.programs ?? [])
                  .flatMap((entry) => entry.past_shifts),
              })}
              programSlug={slug}
              onChanged={async () => {
                await family.reload(); await mappings.reload();
              }}
              onJoinShelter={() => navigation.navigate('MyShelters')} />
          ) : null}
        </>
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
                  {recent.map((group) => (
                    <Text key={group.key} style={typography.small}>
                      {formatDate(group.date)}
                      {group.shelterNames.length
                        ? ` · ${group.shelterNames.join(' + ')}` : ''}
                      {group.totalMeals ? ` · ${group.totalMeals} meals` : ''}
                      {group.roles.length
                        ? ` · ${group.roles.map((role) => roleLabel(role)).join(' · ')}`
                        : ''}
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
