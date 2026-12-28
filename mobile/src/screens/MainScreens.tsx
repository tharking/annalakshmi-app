import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator, Image, Modal, PixelRatio, Pressable,
  ScrollView, Text, View,
  useWindowDimensions,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  DeliveryRun, Offer, Party, Replacement, Shelter, Shift,
  ShiftApplication, ShiftRole,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Eyebrow,
  FilterRow, ListRow, Loading, Notice, RecipeDetails, RoleTiles, Screen,
  type ScreenHandle,
  ResultCount, ScreenHeader, ShelterPicker, SuppliesChecklist, TextField, TextLink,
} from '../components/ui';
import {
  AutoSchedulingStatusCard, lastSuccessfulCookingPartyDate, mainShelterOf,
} from '../components/guardrails';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { sundayActions } from '../utils/sundayActions';
import { displayName } from '../utils/displayName';
import { groupOffers } from '../utils/historyGroups';
import {
  cardMenuLine, confirmDialogDetailLines, partyMenuLine,
} from '../utils/menuDisplay';
import { picsSharedLine, waitingStageLabel } from '../utils/picsLabel';
import {
  firstMatchingMonth, matchingMonthTarget, skipsMonth,
  stepCalendarMonth,
} from '../utils/signupMonths';
import { useShelters } from './OnboardingScreens';
import { GenerateSignupsButton } from '../components/GenerateSundays';
import {
  FamilyInviteShareCard, OnboardingResumeCard,
} from './OnboardingWizardScreens';
import { ProgramSwitcher } from './ProgramScreens';
import { FamilyAvatar, ProfilePictureCard } from '../components/ProfilePicture';
import {
  APP_VERSION, RELEASE_TRACK, checkForOtaUpdate, restartForUpdate,
} from '../utils/release';
import { TRACK_LABEL } from '../utils/releaseLogic';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
const clampN = (v: number, lo: number, hi: number) =>
  Math.min(hi, Math.max(lo, v));
/** Signups sizing relative to screen height (Kamal, Dec 25):
 * percentages of available height, clamp guardrails only, system
 * font scale capped so cards never clip on small phones. */
function useSignupsLayout() {
  const { width, height } = useWindowDimensions();
  const fontScale = Math.min(PixelRatio.getFontScale(), 1.3);
  const font = (v: number, lo: number, hi: number) =>
    clampN(v, lo, hi) * fontScale;
  return {
    gap: clampN(0.01 * height, 6, 12),
    eyebrow: font(0.015 * height, 10.5, 12.5),
    title: font(0.026 * height, 17, 22),
    small: font(0.017 * height, 11.5, 13.5),
    month: font(0.022 * height, 16, 20),
    avatar: clampN(0.038 * height, 26, 34),
    thumb: clampN(0.085 * height, 56, 76),
    pad: clampN(0.055 * width, 16, 28),
  };
}

/** Plain-language labels (audit §5); raw API values never shown. */
const STATUS_LABELS: Record<string, string> = {
  open: 'Needs a family', unassigned: 'Needs a family', assigned: 'Confirmed', confirmed: 'Confirmed',
  waiting_for_pics: 'Needs pics / details', ready_for_post: 'Ready for post',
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

export type SignupFilter = 'needs' | 'mine' | 'open' | 'cook' | 'upcoming' | 'all';
export type SignupRoleFilter = 'all' | 'cook' | 'delivery' | 'together';

interface SignupExtras {
  party?: Party; offer?: Offer; application?: ShiftApplication;
  replacement?: Replacement; deliveryRun?: DeliveryRun;
}

/**
 * One Signup card in the one Signups list. Cook-together, offers,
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
      <Button title="Join this signup" loading={busy}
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

function SignupCard({ s, extras, canManage, canManageShelter, isHost,
  isDelivery, isVolunteer, memberNames, myFamilyName, onDone,
  highlighted = false }: {
  s: Shift; extras: SignupExtras; canManage: boolean;
  canManageShelter?: (id?: string | number) => boolean; isHost: boolean;
  isDelivery: boolean; isVolunteer: boolean;
  memberNames: string[]; myFamilyName?: string;
  onDone: () => Promise<void>;
  /** Exact landing (Sewa Feed View Signup): details start open. */
  highlighted?: boolean;
}) {
  const navigation = useNav();
  const layout = useSignupsLayout();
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
  // Signup's meals needed. The host only corrects, not retypes.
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
  const [detailOpen, setDetailOpen] = useState(highlighted);
  useEffect(() => {
    if (highlighted) setDetailOpen(true);
  }, [highlighted]);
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
        setNotice('No problem. Choose another Signup below, or leave it with us.');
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
  openRoles.push('contributor');
  if (!s.delivery_family) openRoles.push('delivery');
  // Default ask is Cook, never cook+delivery by surprise.
  const chosenAskRole = askRole && openRoles.includes(askRole)
    ? askRole : openRoles.includes('cook') ? 'cook' : openRoles[0];
  const confirmServe = async (
    role: ShiftRole, action: 'accept' | 'ask') => {
    setBusy(true); setError(undefined);
    let preview = s.nearby_group_preview;
    let detail: Shift | undefined;
    try {
      detail = await api.shift(s.id);
      preview = detail.nearby_group_preview ?? preview;
    } catch { /* fall back to card data */ }
    setBusy(false);
    const groupedRole = true; // first join clubs nearby shelters
    const shelters = groupedRole && preview?.shelters?.length
      ? preview.shelters
      : [{ name: s.shelter?.name ?? 'Shelter',
          meals_needed: s.meals_needed ?? 0,
          address: detail?.shelter?.address ?? s.shelter?.address,
          notes: detail?.shelter?.notes ?? s.shelter?.notes,
          city: detail?.shelter?.city ?? s.shelter?.city,
          area: detail?.shelter?.area ?? s.shelter?.area }];
    const bundleTotal = groupedRole && preview
      ? preview.total_meals
      : shelters.reduce((n, x) => n + (x.meals_needed ?? 0), 0);
    const lines = [
      `${formatDate(s.date)}${s.start_time ? ` · ${formatTime(s.start_time)}` : ''}`,
      `Your role: ${roleLabel(role)}`,
      ...shelters.map((x) => `${x.name}: ${x.meals_needed} meals`),
      `Total: ${bundleTotal} meals`,
      ...confirmDialogDetailLines(
        detail?.menu_names ?? s.menu_names,
        groupedRole && preview?.shelters?.length ? shelters
          : [...shelters, ...linked.map((g) => ({
              name: g.name, address: g.address, notes: g.notes,
              city: g.city, area: g.area }))]),
      groupedRole && shelters.length > 1
        ? 'Nearby shelters are grouped into one cooking party. '
          + 'You can unlink a shelter later from this card if it is '
          + 'too much, including the main shelter.'
        : 'Nearby shelters within 10 miles are grouped into one '
          + 'Signup when the first family joins. The host can unlink '
          + 'a shelter later.',
    ];
    const ok = await confirmAction(
      action === 'accept' ? 'Confirm this Signup?' : 'Confirm this Signup?',
      lines.join('\n'),
      action === 'accept' ? 'Yes, we can serve' : 'Sign up');
    if (!ok) return;
    if (action === 'accept' && offer) {
      await act(() => api.acceptOffer(offer.id, role),
        `Confirmed. Thank you for serving. Total ${bundleTotal} meals `
        + `across ${shelters.length} ${plural(shelters.length, 'shelter', 'shelters')}.`);
    } else {
      await act(() => api.applyForShift(s.id, role),
        `Confirmed. Thank you for serving. Total ${bundleTotal} meals. `
        + 'Confirmation sent on WhatsApp.');
    }
  };
  const canAsk = isVolunteer && !isHost && !isDelivery && !isPast
    && stage !== 'completed' && stage !== 'cancelled'
    && openRoles.length > 0 && application?.status !== 'pending'
    && offer?.status !== 'offered' && offer?.status !== 'accepted';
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
    primary = <Button title="Accept invite" loading={busy}
      onPress={() => void confirmServe(chosenAskRole, 'accept')} />;
  } else if (hostSubmit && !(s.consented_photo_count ?? s.photo_count ?? 0)) {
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
        void act(() => api.hostSubmitSignup(s.id, {
          attendees: attendees.trim(), meal: meal.trim(),
          meals_count: Number(meals),
          ...(familyName.trim() ? { family_name: familyName.trim() } : {}),
        }), 'Thank you. This Signup is ready for its thank-you post.');
      }} />;
  } else if (readyManage) {
    primary = <Button title="Review in Thank-you posts" loading={busy}
      onPress={() => navigation.navigate('RecognitionQueue',
        { tab: 'ready' })} />;
  } else if (replacementClaimed && replacement) {
    primary = <Button title="Confirm substitute" loading={busy}
      onPress={() => void confirmThen('Confirm this substitute?',
        'This Signup moves to the substitute family.', 'Confirm substitute',
        () => api.confirmReplacement(replacement.id),
        'Substitute confirmed. This Signup has moved to the new family.')} />;
  } else if (replacementOpen && replacement) {
    primary = <Button title="We can take this Signup" loading={busy}
      onPress={() => void confirmThen('Take this Signup?',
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
              'This records the Signup as served.', 'Delivered',
              () => api.updateDeliveryStatus(deliveryRun.id, 'delivered'),
              'Marked delivered. Thank you for serving.')} />
        </View>
      </View>);
  } else if (canManage && !isPast && stage !== 'completed'
    && stage !== 'cancelled'
    && ((s.pending_applications ?? 0) > 0 || !s.cook_family
      || !s.delivery_family)) {
    // Organizer primary is organizing; own ask/join live in Details.
    primary = <Button loading={busy}
      title={(s.pending_applications ?? 0) > 0
        ? `Review ${s.pending_applications} ${plural(s.pending_applications!, 'ask', 'asks')}`
        : 'Assign family'}
      onPress={() => navigation.navigate('ShiftManage', { shiftId: s.id })} />;
  } else if (canAsk && chosenAskRole) {
    primary = <Button loading={busy}
      title="Sign up"
      onPress={() => void confirmServe(chosenAskRole, 'ask')} />;
  } else if (canJoinParty && party) {
    primary = <GuestAskForm party={party} onDone={onDone} />;
  } else if (stage === 'confirmed' && !isPast && (isHost || canManage)) {
    primary = <Button title="Invite others" loading={busy}
      onPress={() => party
        ? navigation.navigate('PartyDetail', { partyId: party.id })
        : navigation.navigate('MenuPartyCard', { shiftId: s.id })} />;
  } else {
    primary = null;
  }

  // Designer-mock ranking: status pill and accent bar lead the card,
  // date is the eyebrow, cooking/delivering are tinted role tiles.
  const statusText = !isPast
    && ['open', 'unassigned', 'assigned', 'confirmed'].includes(stage)
    ? s.cook_family && !s.delivery_family
      ? 'Driver needed'
      : s.delivery_family && !s.cook_family
        ? 'Cook needed'
        : s.cook_family && s.delivery_family
          ? 'Confirmed' : 'Needs a family'
    : stage === 'waiting_for_pics'
      ? waitingStageLabel(s.consented_photo_count)
      : s.lifecycle_label ?? statusLabel(stage);
  const accent = statusText === 'Needs a family' ? 'maroon' as const
    : statusText === 'Confirmed' || statusText === 'Completed'
      ? 'green' as const
      : statusText.includes('needed') ? 'purple' as const
        : 'gold' as const;
  const mealsText = grouped && totalMeals
    ? `${totalMeals} meals total`
    : s.meals_needed ? `${s.meals_needed} meals` : '';
  return (
    <Card accent={accent}>
      <Pressable accessibilityRole="button"
        accessibilityLabel={`${detailOpen ? 'Hide' : 'View'} signup details, ${s.shelter?.name ?? 'Signup'}, ${formatDate(s.date)}`}
        onPress={() => setDetailOpen(!detailOpen)}
        style={{ gap: layout.gap * 1.2 }}>
      <View style={{ gap: layout.gap }}>
        <View style={{ gap: layout.gap * 0.6 }}>
          <Text style={{ fontFamily: fonts.bold, color: colors.maroon,
            fontSize: layout.eyebrow, letterSpacing: 0.8,
            textTransform: 'uppercase' }}>
            {formatDate(s.date)}
            {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
            {mealsText ? ` · ${mealsText}` : ''} {detailOpen ? '⌃' : '›'}
          </Text>
          <Text style={{ fontFamily: fonts.bold, color: colors.text,
            fontSize: layout.title,
            lineHeight: layout.title * 1.25 }}>
            {grouped
              ? linked.length === 1
                ? `${s.shelter?.name ?? 'Signup'} + ${linked[0].name}`
                : `${s.shelter?.name ?? 'Signup'} + ${linked.length} more`
              : s.shelter?.name ?? 'Signup'}
          </Text>
          {grouped ? (
            <Text style={{ fontFamily: fonts.regular,
              color: colors.muted, fontSize: layout.small }}>
              {[`${s.shelter?.name ?? 'Primary'} ${s.meals_needed ?? 0}`,
                ...linked.map((g) => `${g.name} ${g.meals_needed}`)]
                .join(' · ')}
            </Text>) : null}
          {/* Pill below the title (approved mock): never overlaps a
              long shelter name, status stays one short phrase. */}
          {!['Needs a family', 'Driver needed', 'Cook needed',
            'Confirmed'].includes(statusText) ? (
            <View style={{ flexDirection: 'row',
              marginTop: layout.gap * 0.4 }}>
              <Chip label={statusText} />
            </View>) : null}
          {isHost || isDelivery ? (
            <Text style={typography.small}>
              {isHost ? 'Your family cooks' : 'Your family delivers'}
              {party ? ` · cook-together${spotsLeft !== undefined ? `, ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}` : ''}
            </Text>
          ) : party ? (
            <Text style={typography.small}>
              Cook-together{spotsLeft !== undefined
                ? ` · ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}
            </Text>
          ) : null}
        </View>
      </View>
      <RoleTiles
        cook={{
          label: 'Host',
          emptyLabel: 'Needs host',
          name: s.cook_family
            ? displayName(s.cook_family.name, 'host family') : undefined,
          avatar: !s.cook_family ? (
            <View style={{ width: 32, height: 32, borderRadius: 16,
              borderWidth: 1.5, borderStyle: 'dashed',
              borderColor: colors.maroon, alignItems: 'center',
              justifyContent: 'center' }}>
              <Text style={{ fontFamily: fonts.bold,
                color: colors.maroon }}>?</Text></View>) : s.cook_family ? (
            <FamilyAvatar name={displayName(s.cook_family.name, 'host family')}
              avatarUrl={s.cook_family.avatar_url} size={32} />) : undefined,
        }}
        delivery={{
          label: 'Delivery',
          emptyLabel: 'Needs delivery',
          name: s.delivery_family
            ? displayName(s.delivery_family.name, 'delivery family')
            : undefined,
          avatar: !s.delivery_family ? (
            <View style={{ width: 32, height: 32, borderRadius: 16,
              borderWidth: 1.5, borderStyle: 'dashed',
              borderColor: colors.maroon, alignItems: 'center',
              justifyContent: 'center' }}>
              <Text style={{ fontFamily: fonts.bold,
                color: colors.maroon }}>?</Text></View>) : s.delivery_family ? (
            <FamilyAvatar name={displayName(s.delivery_family.name, 'delivery family')}
              avatarUrl={s.delivery_family.avatar_url} size={32} />) : undefined,
        }} />
      </Pressable>
      {/* Contributing people: overlapping profile-pic circles for
          host, delivery and accepted joiners (adults only, from
          the API; older backend falls back to the two families). */}
      {(() => {
        const people = s.contributors?.length ? s.contributors
          : [s.cook_family, s.delivery_family]
            .filter(Boolean)
            .map((f) => ({ name: displayName(f!.name, 'family'),
              avatar_url: f!.avatar_url }));
        if (!people.length) return null;
        const total = s.contributor_count ?? people.length;
        const shown = people.slice(0, 6);
        return (
          <View style={{ flexDirection: 'row', alignItems: 'center',
            gap: layout.gap }}
            accessibilityLabel={`Contributing: ${people.map((p) => p.name).join(', ')}`}>
            <View style={{ flexDirection: 'row' }}>
              {shown.map((p, i) => (
                <View key={`${p.name}-${i}`}
                  style={{ marginLeft: i === 0 ? 0 : -layout.avatar * 0.32,
                    borderWidth: 2, borderColor: colors.surface,
                    borderRadius: layout.avatar / 2 + 2 }}>
                  <FamilyAvatar name={p.name} avatarUrl={p.avatar_url}
                    size={layout.avatar} />
                </View>
              ))}
            </View>
            <Text style={{ fontFamily: fonts.regular,
              color: colors.muted, fontSize: layout.small }}>
              {total} {plural(total, 'person', 'people')} contributing
            </Text>
          </View>
        );
      })()}
      {/* Completed cards show uploaded pics only when pics exist:
          no placeholders, no strip when nothing was uploaded. */}
      {stage === 'completed' && s.photo_thumbnails?.length ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="View signup photos"
          onPress={() => navigation.navigate('PhotoUpload',
            { shiftId: s.id, partyId: s.party_id ?? undefined })}
          style={{ flexDirection: 'row', gap: layout.gap }}>
          {s.photo_thumbnails.slice(0, 4).map((uri, i) => (
            <Image key={`${uri}-${i}`} source={{ uri }}
              style={{ width: layout.thumb, height: layout.thumb,
                borderRadius: layout.thumb * 0.18 }}
              accessibilityLabel="Signup photo" />
          ))}
        </Pressable>
      ) : null}
      {grouped && detailOpen ? (<>
        <Text style={typography.small}>
          One grouped Signup:{' '}
          {[`${s.shelter?.name ?? 'Primary'} (${s.meals_needed ?? 0})`,
            ...linked.map((g) => `${g.name} (${g.meals_needed})`)].join(' + ')}
          {' '}— cook {totalMeals} meals in one go, one menu, one
          cooking party, one delivery pickup
          {s.group?.delivery_pickup
            ? ` from ${s.group.delivery_pickup.address
              || `the host family's place`}`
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
                + `from this grouped Signup? It will need a family `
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
                + `grouped Signup? ${g.name} will need a family again `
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
      {(() => {
        const line = cardMenuLine({
          menuNames: s.menu_names, isPast, stage,
          hasCook: Boolean(s.cook_family),
          hasDelivery: Boolean(s.delivery_family),
        });
        return line ? <Text style={typography.small}>{line}</Text> : null;
      })()}
      {s.delivery_details && !isPast
        && (isDelivery || isHost || canManage) ? (
        <View style={{ gap: 2 }}>
          <Text style={typography.small}>
            Pickup: {s.delivery_details.pickup.address
              ?? `host family's place`}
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
              {d.notes?.trim() ? `\n${d.notes.trim()}` : ''}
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
          {picsSharedLine(s.consented_photo_count) ? ` · ${picsSharedLine(s.consented_photo_count)}` : ' · no pics yet'}.
          {prefillSource ? ` ${prefillSource}` : ''}
        </Text>
        <TextLink
          title={hostFormOpen || placeholderFamily
            ? 'Hide host details' : 'Check / edit who attended, meal and meals'}
          onPress={() => setHostFormOpen(!hostFormOpen)} />
        {hostFormOpen || placeholderFamily ? (<>
          <Text style={typography.small}>
            Prefilled from your family, menu and this Signup — correct
            anything, add pics, then confirm.
          </Text>
          {placeholderFamily ? (<>
            <Notice message="Add the host family's real name, so the thank-you post does not say 'My family'." tone="error" />
            <TextField required label="Host family name" value={familyName}
              onChangeText={setFamilyName} placeholder="e.g. Sharma family" />
          </>) : null}
          <TextField required label="Who attended" value={attendees}
            onChangeText={(v) => { edited.current.attendees = true; setAttendees(v); }} placeholder="Names of everyone who cooked" />
          <TextField required label="Meal prepared" value={meal}
            onChangeText={(v) => { edited.current.meal = true; setMeal(v); }} placeholder="e.g. Rajma, rice and salad" />
          <TextField required label="Number of meals" value={meals}
            onChangeText={(v) => { edited.current.meals = true; setMeals(v); }} keyboardType="numeric" />
        </>) : null}
      </>) : null}
      {((canAsk && !canManage) || offer?.status === 'offered') && openRoles.length > 1 ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {openRoles.map((role) => (
            <Chip key={role} selected={chosenAskRole === role}
              label={role === 'cook_delivery' ? 'Host + deliver'
                : role === 'cook' ? 'Host'
                : role === 'contributor' ? 'Contributor' : 'Deliver'}
              onPress={() => setAskRole(role)} />
          ))}
        </View>
      ) : null}
      {primary}
      {offer?.status === 'offered' && actions.ask ? (
        <TextLink danger title="Skip this invite" disabled={busy}
          onPress={() => void confirmThen("Skip this invite?",
            'You will not be invited to this Signup again. Other dates are shown after skipping.',
            "Skip", () => api.declineOffer(offer.id),
            'Skipped. Choose another date below if you like.')} />
      ) : null}
      {alternates.length && offer && actions.ask ? (
        <View style={{ gap: 4 }}>
          <Text style={typography.small}>Or choose another Signup:</Text>
          {alternates.slice(0, 3).map((alt) => (
            <TextLink key={String(alt.id)} disabled={busy}
              title={`${formatDate(alt.date)}${alt.shelter?.name ? ` · ${alt.shelter.name}` : ''}`}
              onPress={() => void act(
                () => api.chooseAlternate(offer.id, alt.id),
                'Signup chosen. Thank you for serving.')} />
          ))}
        </View>
      ) : null}
      {/* Upload pics is a main job after serving, not a detail:
          surface it on the card, not behind the Details toggle. */}
      {(isHost || canManage) && actions.uploadPics ? (
        <TextLink title={`Upload pics${s.consented_photo_count ? ` (${s.consented_photo_count} shared)` : ''}`}
          onPress={() => navigation.navigate('PhotoUpload',
            { shiftId: s.id, partyId: s.party_id ?? undefined })} />
      ) : null}
      {/* State secondary actions */}
      {stage === 'confirmed' && !isPast
        && (isHost || canManage || s.is_team_member
          || s.contribute_cta) ? (
        <TextLink title="Menu & supplies"
          onPress={() => navigation.navigate('MenuPartyCard',
            { shiftId: s.id })} />) : null}
      {!isPast && stage === 'confirmed'
        && (isDelivery || isHost || canManage) ? (
        <TextLink title="Delivery route"
          onPress={() => setDetailOpen(true)} />) : null}
      {detailOpen ? (
        <View style={{ gap: 4 }}>
          {[{ name: s.shelter?.name, address: s.shelter?.address,
              notes: s.shelter?.notes, city: s.shelter?.city,
              area: s.shelter?.area },
            ...linked.map((g) => ({ name: g.name, address: g.address,
              notes: g.notes, city: g.city, area: g.area }))]
            .filter((sh) => sh.address?.trim() || sh.notes?.trim())
            .map((sh, i) => (
              <Text key={`${sh.name ?? 'shelter'}-${i}`}
                style={typography.small}>
                {sh.name ? `${sh.name}: ` : ''}
                {sh.address?.trim()
                  || [sh.area, sh.city].filter(Boolean).join(', ')}
                {sh.notes?.trim() ? `\n${sh.notes.trim()}` : ''}
              </Text>
            ))}
          {party ? (<>
            <Text style={typography.small}>
              Cook together with {displayName(party.host_family?.name, 'the host family')}
              {party.address ? ` · ${party.address}`
                : ' · address shared after the host family accepts you.'}
            </Text>
            <TextLink title="Invite card and who asked to join"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: party.id })} />
            {party && !party.my_join_status && !isHost && isPast ? (
              <Text style={typography.small}>
                This cook-together Signup has passed, so asking to join is closed.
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
                'Your family keeps this Signup until another family confirms they can take it.',
                'Find a substitute', () => api.requestReplacement(offer.id),
                'We are looking for a substitute. You keep this Signup until another family confirms.')} />
          ) : null}
          {application?.status === 'pending' ? (
            <TextLink danger title="Withdraw my ask" disabled={busy}
              onPress={() => void confirmThen('Withdraw this ask?',
                'Your family will no longer be asking for this Signup. You can ask again any time.',
                'Withdraw', () => api.withdrawApplication(application.id),
                'Ask withdrawn.')} />
          ) : null}
          {replacementClaimed && replacement ? (
            <TextLink danger title="Decline substitute" disabled={busy}
              onPress={() => void confirmThen('Decline this substitute?',
                'We will keep looking for another family for this Signup.',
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
                  ? 'Your family keeps this Signup.'
                  : 'The family who asked keeps this Signup.',
                replacement.is_mine ? 'Keep our Signup' : 'Cancel request',
                () => api.cancelReplacement(replacement.id),
                replacement.is_mine
                  ? 'Cancelled. Your family keeps this Signup.'
                  : 'Substitute request cancelled.')} />
          ) : null}
          {canAsk && canManage && chosenAskRole ? (<>
            <Text style={typography.small}>Your family can also ask:</Text>
            {openRoles.length > 1 ? (
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {openRoles.map((role) => (
                  <Chip key={role} selected={chosenAskRole === role}
                    label={role === 'cook_delivery' ? 'Host (cook + deliver)'
                      : role === 'cook' ? 'Cook' : 'Deliver'}
                    onPress={() => setAskRole(role)} />
                ))}
              </View>
            ) : null}
            <TextLink disabled={busy}
              title={chosenAskRole === 'cook_delivery' ? 'Host this signup' : chosenAskRole === 'cook' ? 'Sign up as host' : chosenAskRole === 'contributor' ? 'Sign up as contributor' : 'Sign up to deliver'}
              onPress={() => void confirmServe(chosenAskRole, 'ask')} />
          </>) : null}
          {canManage ? (
            <TextLink title="Assign / manage this Signup"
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

/** Cook-together party with no Signup in the list (rare): same card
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
    <Card accent="purple">
      <Eyebrow>
        Cook together · {formatDate(party.date)}
        {party.start_time ? ` · ${formatTime(party.start_time)}` : ''}
      </Eyebrow>
      <Text style={typography.heading}>
        {party.title ?? displayName(party.host_family?.name, 'Cook together')}
      </Text>
      <Text style={typography.small}>
        Cook together
        {party.invite_card?.shelter ? ` · serving ${party.invite_card.shelter.name}` : ''}
        {spotsLeft !== undefined ? ` · ${spotsLeft} guest ${plural(spotsLeft, 'spot', 'spots')} open` : ''}
        {party.address ? ` · ${party.address}` : ' · address shared after the host family accepts you.'}
      </Text>
      <Text style={typography.small}>
        {partyMenuLine(party.invite_card?.menu)}
      </Text>
      {party.my_join_status
        ? <Chip label={`You asked to join: ${statusLabel(party.my_join_status)}`} selected /> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {isVolunteer && !party.my_join_status && !party.invite_card?.is_host
        && String(party.date ?? '') < localTodayISO() ? (
        <Notice message="This cook-together Signup has passed, so asking to join is closed." />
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
 * The one Signups list, by month (Kamal, Dec 25): ‹ Month Year ›
 * pager forward/back into history, Plus / Filter top-right like
 * Manage Volunteers, multiple filters (needs/status, mine,
 * shelter, past/upcoming) with only applied filters shown as
 * ×-out chips, and
 * sorting. Deep links from Home / Manage / Profile land here with
 * a preset that maps onto the same filter system.
 */
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May',
  'June', 'July', 'August', 'September', 'October', 'November',
  'December'];
const MONTH_SHORT = MONTH_NAMES.map((m) => m.slice(0, 3));
type NeedsKey = 'needs_host' | 'needs_delivery' | 'needs_menu'
  | 'pending_pics' | 'ready_to_post' | 'completed';
type MineKey = 'mine' | 'my_hosting' | 'my_delivering';
type WhenKey = 'upcoming' | 'past';
type SortKey = 'date' | 'shelter' | 'meals' | 'status';
const NEEDS_OPTIONS: [NeedsKey, string][] = [
  ['needs_host', 'Needs host'],
  ['needs_delivery', 'Needs delivery'],
  ['needs_menu', 'Needs menu'],
  ['pending_pics', 'Needs pics / details'],
  ['ready_to_post', 'Ready to post'],
  ['completed', '✓ Completed'],
];
const WHEN_OPTIONS: [WhenKey, string][] = [
  ['upcoming', 'Upcoming'],
  ['past', 'Past'],
];
const MINE_OPTIONS: [MineKey, string][] = [
  ['mine', 'Mine'],
  ['my_hosting', 'My family hosting'],
  ['my_delivering', 'My family delivering'],
];
const SORT_OPTIONS: [SortKey, string][] = [
  ['date', 'Date'], ['shelter', 'Shelter'],
  ['meals', 'Meals'], ['status', 'Status'],
];

export function ShiftsScreen({ route }: {
  route?: { params?: { filter?: SignupFilter; role?: SignupRoleFilter;
    shelterId?: string; resetAt?: number;
    date?: string; needs?: string; when?: string;
    firstMatch?: boolean; shiftId?: string } };
}) {
  const navigation = useNav();
  const layout = useSignupsLayout();
  const {
    currentProgram, isSupervisor, isCoordinator, isVolunteer,
    isOrganizer, organizerShelterIds,
    coordinatorShelterIds, user, hasFamily,
  } = useAuth();
  const slug = currentProgram?.slug;
  const today = localTodayISO();
  const [curY, curM] = today.split('-').map(Number);
  const [month, setMonth] = useState(() => {
    const [dy, dm] = (route?.params?.date ?? '').split('-').map(Number);
    return dy && dm ? { y: dy, m: dm - 1 } : { y: curY, m: curM - 1 };
  });
  const monthKey = `${month.y}-${String(month.m + 1).padStart(2, '0')}`;
  const monthFrom = `${monthKey}-01`;
  const monthTo = `${monthKey}-${String(
    new Date(month.y, month.m + 1, 0).getDate()).padStart(2, '0')}`;
  const isCurrentMonth = month.y === curY && month.m === curM - 1;
  const isPastMonth = monthKey < today.slice(0, 7);

  const preset = (f?: SignupFilter, role?: SignupRoleFilter,
    shelterId?: string, needsParam?: string, whenParam?: string) => {
    const exact = (needsParam ?? '').split(',')
      .filter((k): k is NeedsKey => NEEDS_OPTIONS
        .some(([v]) => v === k));
    const needs: NeedsKey[] = exact.length ? exact
      : f === 'needs'
      ? ['needs_host', 'needs_delivery', 'needs_menu',
        'pending_pics', 'ready_to_post']
      : f === 'open' ? ['needs_host', 'needs_delivery'] : [];
    const mineSel: MineKey[] = f === 'mine' ? ['mine'] : [];
    if (role === 'cook' && !needs.includes('needs_host')) {
      needs.push('needs_host');
    }
    if (role === 'delivery' && !needs.includes('needs_delivery')) {
      needs.push('needs_delivery');
    }
    const whenSel = (whenParam ?? '').split(',')
      .filter((k): k is WhenKey => WHEN_OPTIONS
        .some(([v]) => v === k));
    return {
      needs, mineSel, whenSel,
      shelters: shelterId && shelterId !== 'all' ? [shelterId] : [],
      cookTogether: f === 'cook' || role === 'together',
    };
  };
  const initial = route?.params?.shiftId
    ? { needs: [] as NeedsKey[], mineSel: [] as MineKey[],
        whenSel: [] as WhenKey[],
        shelters: [] as string[], cookTogether: false }
    : preset(route?.params?.filter, route?.params?.role,
      route?.params?.shelterId, route?.params?.needs,
      route?.params?.when);
  // Assign families: land on the first month that actually has an
  // upcoming host/delivery need, not the current month (Kamal:
  // late in a month it often has few/none left). Pending holds
  // the preset filter key; it resolves only against the
  // matching-months list fetched for exactly those filters, and
  // any manual filter change cancels it.
  const firstMatchKeyFor = (needs: NeedsKey[], mine: MineKey[],
    when: WhenKey[], shelters: string[], cook: boolean) =>
    [needs.join(','), mine.join(','), when.join(','),
      shelters.join(','), cook, 'all'].join('|');
  const [firstMatchPending, setFirstMatchPending] =
    useState<string | null>(route?.params?.firstMatch
      ? firstMatchKeyFor(initial.needs, initial.mineSel,
        initial.whenSel, initial.shelters, initial.cookTogether)
      : null);
  const [needsSel, setNeedsSel] = useState<NeedsKey[]>(initial.needs);
  const [mineSel, setMineSel] = useState<MineKey[]>(initial.mineSel);
  const [whenSel, setWhenSel] = useState<WhenKey[]>(initial.whenSel);
  const [shelterSel, setShelterSel] = useState<string[]>(initial.shelters);
  const [cookTogether, setCookTogether] = useState(initial.cookTogether);
  const [matchMode, setMatchMode] = useState<'all' | 'any'>('all');
  const [sortKey, setSortKey] = useState<SortKey>('date');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [plusOpen, setPlusOpen] = useState(false);
  const [plusMode, setPlusMode] = useState<'menu' | 'add' | 'generate'>('menu');
  const [addShelter, setAddShelter] = useState<Shelter | undefined>();
  const [addDate, setAddDate] = useState('');
  const [addMeals, setAddMeals] = useState('');
  const [addBusy, setAddBusy] = useState(false);
  const [addNotice, setAddNotice] = useState<string | undefined>();
  const [addError, setAddError] = useState<string | undefined>();
  const organizerShelters = useAsync(
    () => (slug && isOrganizer ? api.shelters(slug, true)
      : Promise.resolve([] as Shelter[])), [slug, isOrganizer]);
  const [filterOpen, setFilterOpen] = useState(false);
  const [showCount, setShowCount] = useState(30);
  // Exact Signup landing (Sewa Feed View Signup): the card to
  // expand/highlight/scroll to, fetched directly when the month
  // list does not carry it (linked shelter, page limit, …).
  const [targetShiftId, setTargetShiftId] = useState<string | undefined>(
    route?.params?.shiftId);
  const [targetCard, setTargetCard] = useState<Shift | undefined>();
  const [targetError, setTargetError] = useState<string | undefined>();
  const screenRef = useRef<ScreenHandle>(null);
  const scrolledFor = useRef<string | undefined>(undefined);
  useEffect(() => {
    // A shortcut that names a view is a fresh entry: filters it
    // does not name reset instead of silently retaining a shelter
    // or role filter from an earlier visit (#15).
    if (route?.params?.shiftId) {
      setFirstMatchPending(null);
      // Exact landing wins over any filter the caller also sent:
      // clear everything that could hide the target card.
      setTargetShiftId(route.params.shiftId);
      setTargetCard(undefined); setTargetError(undefined);
      scrolledFor.current = undefined;
      setNeedsSel([]); setMineSel([]); setWhenSel([]); setShelterSel([]);
      setCookTogether(false); setMatchMode('all');
      setSortKey('date'); setSortDir('asc');
      const [dy, dm] = (route.params.date ?? '').split('-').map(Number);
      if (dy && dm) setMonth({ y: dy, m: dm - 1 });
    } else if (route?.params?.filter || route?.params?.role
      || route?.params?.shelterId || route?.params?.date
      || route?.params?.needs || route?.params?.when
      || route?.params?.firstMatch) {
      setTargetShiftId(undefined); setTargetCard(undefined);
      const p = preset(route.params.filter, route.params.role,
        route.params.shelterId, route.params.needs,
        route.params.when);
      setFirstMatchPending(route.params.firstMatch
        ? firstMatchKeyFor(p.needs, p.mineSel, p.whenSel,
          p.shelters, p.cookTogether)
        : null);
      setNeedsSel(p.needs); setMineSel(p.mineSel);
      setWhenSel(p.whenSel);
      setShelterSel(p.shelters); setCookTogether(p.cookTogether);
      setMatchMode('all');
      // Exact Signup links land in that Signup's month, not
      // always the current month.
      const d = route.params.date;
      const [dy, dm] = (d ?? '').split('-').map(Number);
      setMonth(dy && dm ? { y: dy, m: dm - 1 }
        : { y: curY, m: curM - 1 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route?.params?.filter, route?.params?.role,
    route?.params?.shelterId, route?.params?.date,
    route?.params?.needs, route?.params?.when,
    route?.params?.firstMatch, route?.params?.shiftId,
    route?.params?.resetAt]);
  useEffect(() => {
    if (!targetShiftId) return;
    let live = true;
    void (async () => {
      try {
        const shift = await api.shift(targetShiftId);
        const card = shift.primary_shift_id
          ? await api.shift(shift.primary_shift_id) : shift;
        if (!live) return;
        setTargetCard(card); setTargetError(undefined);
        const [dy, dm] = String(card.date).split('-').map(Number);
        if (dy && dm) {
          setMonth((prev) => (prev.y === dy && prev.m === dm - 1
            ? prev : { y: dy, m: dm - 1 }));
        }
      } catch (e) {
        if (live) {
          setTargetError(e instanceof Error ? e.message
            : 'Could not open that Signup.');
        }
      }
    })();
    return () => { live = false; };
  }, [targetShiftId, route?.params?.resetAt]);
  const filtersKey = [needsSel.join(','), mineSel.join(','),
    whenSel.join(','), shelterSel.join(','), cookTogether,
    matchMode, sortKey,
    sortDir].join('|');
  useEffect(() => { setShowCount(30); }, [monthKey, filtersKey]);
  const toggleIn = <T,>(list: T[], value: T,
    set: (v: T[]) => void) => set(list.includes(value)
    ? list.filter((x) => x !== value) : [...list, value]);
  const clearFilters = () => {
    setFirstMatchPending(null);
    setNeedsSel([]); setMineSel([]); setWhenSel([]); setShelterSel([]);
    setCookTogether(false);
  };
  const appliedCount = needsSel.length + mineSel.length
    + whenSel.length + shelterSel.length + (cookTogether ? 1 : 0);

  // Issue #79: arrows skip months with no matching Signup. The
  // months endpoint replicates the list predicates for the applied
  // filters; on failure the pager falls back to calendar stepping.
  const monthsKey = [slug ?? '', needsSel.join(','), mineSel.join(','),
    whenSel.join(','), shelterSel.join(','), cookTogether,
    matchMode].join('|');
  const monthsState = useAsync(async () => ({
    key: monthsKey,
    months: (await api.shiftMonths(slug, {
      needs: needsSel.join(',') || undefined,
      mine: mineSel.join(',') || undefined,
      when: whenSel.join(',') || undefined,
      shelter: shelterSel.join(',') || undefined,
      cook_together: cookTogether || undefined,
      match: matchMode,
    })).months,
  }), [monthsKey], { pollMs: LIST_POLL_MS });
  const matchingMonths = monthsState.data?.key === monthsKey
    ? monthsState.data.months : undefined;
  const prevTarget = matchingMonths
    ? matchingMonthTarget(matchingMonths, month, -1) : undefined;
  const nextTarget = matchingMonths
    ? matchingMonthTarget(matchingMonths, month, 1) : undefined;
  const monthsFailed = Boolean(monthsState.error) && !matchingMonths;
  useEffect(() => {
    if (!firstMatchPending) return;
    if (monthsKey.split('|').slice(1).join('|')
      !== firstMatchPending) {
      setFirstMatchPending(null);
    } else if (matchingMonths) {
      const target = firstMatchingMonth(
        matchingMonths, { y: curY, m: curM - 1 });
      setFirstMatchPending(null);
      if (target) setMonth(target);
    } else if (monthsFailed && !monthsState.refreshing) {
      // Months endpoint down: stay on the current month with the
      // preset filters rather than trapping on a spinner.
      setFirstMatchPending(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [firstMatchPending, matchingMonths, monthsFailed,
    monthsState.refreshing, monthsKey]);
  // A tap while the matching-months fetch is still in flight (or
  // after it failed) must not be a dead arrow: queue the step,
  // refetch, and apply it to the nearest matching month when the
  // list lands. Calendar stepping is only the last resort after a
  // failed refetch, so Sep + Mine + next lands on Dec, not Oct.
  const [pendingStep, setPendingStep] = useState<-1 | 1 | null>(null);
  const stepMonth = (delta: -1 | 1) => {
    setFirstMatchPending(null);
    if (matchingMonths) {
      const target = delta < 0 ? prevTarget : nextTarget;
      if (target) setMonth(target);
    } else {
      setPendingStep(delta);
      void monthsState.reload();
    }
  };
  useEffect(() => {
    if (!pendingStep) return;
    if (matchingMonths) {
      const target = matchingMonthTarget(
        matchingMonths, month, pendingStep);
      setPendingStep(null);
      if (target) setMonth(target);
    } else if (monthsFailed && !monthsState.refreshing) {
      setPendingStep(null);
      setMonth(stepCalendarMonth(month, pendingStep));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingStep, matchingMonths, monthsFailed, monthsState.refreshing]);
  const prevDisabled = matchingMonths ? !prevTarget : false;
  const nextDisabled = matchingMonths ? !nextTarget : false;
  const monthLabel = (t: { y: number; m: number }) =>
    `${MONTH_NAMES[t.m]} ${t.y}`;
  const skipCaption = matchingMonths
    && (skipsMonth(month, prevTarget ?? null)
      || skipsMonth(month, nextTarget ?? null))
    ? `${prevTarget ? `‹ ${MONTH_SHORT[prevTarget.m]} ${prevTarget.y} · ` : ''}`
      + `${nextTarget ? `${MONTH_SHORT[nextTarget.m]} ${nextTarget.y} › — ` : ''}`
      + 'arrows skip months with no match'
    : null;

  const bundle = useAsync(async () => {
    const shifts = await api.shifts(slug, {
      from: monthFrom, to: monthTo, limit: 500,
    });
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
    // A live substitute request in the shown month must land on
    // its card even when its Signup was outside the month fetch
    // (opened on a linked shelter). Fetch those few directly.
    const loaded = new Set(shifts.map((s) => String(s.id)));
    const missing = [...new Set(replacements
      .map((r) => String(r.primary_shift_id ?? r.shift))
      .filter((id) => !loaded.has(id)))];
    const fetched = missing.length
      ? (await Promise.allSettled(missing.map((id) => api.shift(id))))
        .filter((r): r is PromiseFulfilledResult<Shift> =>
          r.status === 'fulfilled')
        .map((r) => r.value)
        .filter((s) => String(s.date).startsWith(monthKey))
      : [];
    return {
      // Tag the payload with the month it was fetched for. On a
      // month change useAsync keeps the previous month's data
      // until the fetch lands; without the tag the new month
      // filters that stale data to zero and flashes
      // "No Signups" before the real list arrives (Kamal).
      monthKey,
      shifts: [...shifts, ...fetched],
      parties: pick<Party[]>(0, []),
      offers: pick<Offer[]>(1, []),
      applications: pick<ShiftApplication[]>(2, []),
      replacements,
      deliveryRuns: pick<DeliveryRun[]>(5, []),
      family: pick(6, undefined as Awaited<ReturnType<typeof api.myFamily>> | undefined),
    };
  }, [slug, hasFamily, monthKey], { pollMs: LIST_POLL_MS });
  const data = bundle.data;
  const bundleStale = !data || data.monthKey !== monthKey;
  const showListLoading = Boolean(firstMatchPending) || bundle.loading
    || (bundleStale && !bundle.error);
  // Filters apply to the loaded month instantly, but the
  // matching-months list behind the arrows refetches; say so
  // instead of silently updating the pager a moment later.
  const filtersUpdating = monthsState.data?.key !== monthsKey
    && !monthsState.error;
  // One card per grouped Signup: linked shifts never list separately.
  const sorted = [...new Map(
    (data?.shifts ?? []).map((s) => [String(s.id), s] as const)).values()]
    .filter((s) => !s.primary_shift_id && !s.is_linked
      && String(s.date).startsWith(monthKey));
  // Exact landing: a fetched target the month list missed (page
  // limit, linked primary) still gets its card in this month.
  if (targetCard && String(targetCard.date).startsWith(monthKey)
    && !sorted.some((s) => String(s.id) === String(targetCard.id))) {
    sorted.push(targetCard);
  }
  const isTarget = (s: Shift) => Boolean(targetShiftId) && (
    String(s.id) === targetShiftId
    || String(s.id) === String(targetCard?.id ?? '')
    || (s.linked_shifts ?? []).some(
      (g) => String(g.shift_id) === targetShiftId));
  const partyByShift = new Map<string, Party>();
  for (const p of data?.parties ?? []) {
    if (p.shift) partyByShift.set(String(p.shift), p);
  }
  const shiftIds = new Set(sorted.map((s) => String(s.id)));
  const partyOnly = (data?.parties ?? []).filter(
    (p) => (!p.shift || !shiftIds.has(String(p.shift)))
      && String(p.date ?? '').startsWith(monthKey));
  const offerByShift = new Map((data?.offers ?? [])
    .filter((o) => o.shift?.id).map((o) => [String(o.shift!.id), o]));
  const applicationByShift = new Map((data?.applications ?? [])
    .filter((a) => a.status === 'pending')
    .map((a) => [String(a.shift), a]));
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
  const extrasFor = (s: Shift): SignupExtras => ({
    party: partyByShift.get(String(s.id))
      ?? (s.party_id ? (data?.parties ?? []).find(
        (p) => String(p.id) === String(s.party_id)) : undefined),
    offer: offerByShift.get(String(s.id)),
    application: applicationByShift.get(String(s.id)),
    replacement: replacementByShift.get(String(s.id))
      ?? (s.linked_shifts ?? []).map(
        (g) => replacementByShift.get(String(g.shift_id)))
        .find(Boolean),
    deliveryRun: deliveryByShift.get(String(s.id)),
  });
  const canManage = (id?: string | number) => isSupervisor
    || (id !== undefined && (coordinatorShelterIds.includes(String(id))
      || organizerShelterIds.includes(String(id))));
  const isMineState = (s: Shift) => mine(s)
    || Boolean(user?.family_id && (s.contributor_family_ids ?? [])
      .map(String).includes(String(user.family_id)))
    || Boolean(extrasFor(s).application)
    || extrasFor(s).offer?.status === 'offered'
    || Boolean(extrasFor(s).replacement?.is_mine)
    || Boolean(extrasFor(s).replacement?.is_claimed_by_me);
  const stage = (s: Shift) => sundayActions(stageOf(s), String(s.date),
    today, Boolean(s.cook_family)).stage;
  const needsPred = (s: Shift, key: NeedsKey) => {
    const st = stage(s);
    const future = String(s.date) >= today;
    switch (key) {
      case 'needs_host': return future && !s.cook_family
        && st !== 'completed' && st !== 'cancelled';
      case 'needs_delivery': return future && !s.delivery_family
        && st !== 'completed' && st !== 'cancelled';
      case 'needs_menu': return future && Boolean(s.cook_family)
        && !s.menu_names?.length
        && st !== 'completed' && st !== 'cancelled';
      case 'pending_pics': return st === 'waiting_for_pics';
      case 'ready_to_post': return st === 'ready_for_post';
      case 'completed': return st === 'completed';
    }
  };
  const whenPred = (date: string, key: WhenKey) => (
    key === 'upcoming' ? date >= today : date < today);
  const minePred = (s: Shift, key: MineKey) => (
    key === 'mine' ? isMineState(s)
      : key === 'my_hosting'
        ? Boolean(user?.family_id && s.cook_family?.id
          && String(user.family_id) === String(s.cook_family.id))
        : Boolean(user?.family_id && s.delivery_family?.id
          && String(user.family_id) === String(s.delivery_family.id)));
  const shelters = [...new Map(sorted.flatMap((s) => [
    ...(s.shelter?.name
      ? [[String(s.shelter.id ?? s.shelter.name), s.shelter.name] as const]
      : []),
    ...(s.linked_shifts ?? []).map(
      (g) => [String(g.shelter_id), g.name] as const),
  ])).entries()];
  const shelterPred = (s: Shift) => shelterSel.some((id) =>
    String(s.shelter?.id ?? s.shelter?.name) === id
    || (s.linked_shifts ?? []).some((g) => String(g.shelter_id) === id)
    || String(extrasFor(s).replacement?.shelter?.id ?? '') === id);
  const matches = (s: Shift) => {
    const sections: boolean[] = [];
    if (needsSel.length) {
      sections.push(needsSel.some((k) => needsPred(s, k)));
    }
    if (mineSel.length) {
      sections.push(mineSel.some((k) => minePred(s, k)));
    }
    if (whenSel.length) {
      sections.push(whenSel.some((k) => whenPred(String(s.date), k)));
    }
    if (shelterSel.length) sections.push(shelterPred(s));
    if (cookTogether) {
      sections.push(Boolean(s.party_id || extrasFor(s).party));
    }
    if (!sections.length) return true;
    return matchMode === 'all'
      ? sections.every(Boolean) : sections.some(Boolean);
  };
  const statusRank = (s: Shift) => (
    needsPred(s, 'needs_host') ? 0
      : needsPred(s, 'needs_delivery') ? 1
        : needsPred(s, 'needs_menu') ? 2
          : stage(s) === 'waiting_for_pics' ? 3
            : stage(s) === 'ready_for_post' ? 4
              : stage(s) === 'completed' ? 6
                : stage(s) === 'cancelled' ? 7 : 5);
  const visible = sorted.filter(matches).sort((a, b) => {
    const dir = sortDir === 'asc' ? 1 : -1;
    let cmp = 0;
    if (sortKey === 'date') {
      cmp = String(a.date).localeCompare(String(b.date));
    } else if (sortKey === 'shelter') {
      cmp = (a.shelter?.name ?? '').localeCompare(b.shelter?.name ?? '');
    } else if (sortKey === 'meals') {
      cmp = (a.total_meals ?? a.meals_needed ?? 0)
        - (b.total_meals ?? b.meals_needed ?? 0);
    } else {
      cmp = statusRank(a) - statusRank(b);
    }
    return cmp * dir
      || String(a.date).localeCompare(String(b.date));
  });
  const visibleParties = partyOnly.filter((p) => {
    if (whenSel.length && !whenSel.some(
      (k) => whenPred(String(p.date ?? ''), k))) return false;
    if (needsSel.length && !cookTogether) return false;
    if (shelterSel.length && !shelterSel.some((id) =>
      String(p.invite_card?.shelter?.id ?? '') === id
      || p.invite_card?.shelter?.name === id
      || (p.linked_shifts ?? p.group_shelters ?? []).some(
        (g) => String(g.shelter_id) === id || g.name === id))) {
      return false;
    }
    if (mineSel.length && !p.my_join_status
      && !p.invite_card?.is_host) return false;
    return true;
  });
  const memberNames = (data?.family?.members ?? [])
    .map((m) => m.name).filter(Boolean);
  const appliedChips: { key: string; label: string;
    remove: () => void }[] = [
    ...needsSel.map((k) => ({
      key: `needs-${k}`,
      label: NEEDS_OPTIONS.find(([v]) => v === k)?.[1] ?? k,
      remove: () => setNeedsSel(needsSel.filter((x) => x !== k)),
    })),
    ...mineSel.map((k) => ({
      key: `mine-${k}`,
      label: MINE_OPTIONS.find(([v]) => v === k)?.[1] ?? k,
      remove: () => setMineSel(mineSel.filter((x) => x !== k)),
    })),
    ...whenSel.map((k) => ({
      key: `when-${k}`,
      label: WHEN_OPTIONS.find(([v]) => v === k)?.[1] ?? k,
      remove: () => setWhenSel(whenSel.filter((x) => x !== k)),
    })),
    ...shelterSel.map((id) => ({
      key: `shelter-${id}`,
      label: shelters.find(([sid]) => sid === id)?.[1] ?? 'Shelter',
      remove: () => setShelterSel(shelterSel.filter((x) => x !== id)),
    })),
    ...(cookTogether ? [{
      key: 'cook-together', label: 'Cook together',
      remove: () => setCookTogether(false),
    }] : []),
  ];
  const circleButton = (label: string, glyph: string,
    onPress: () => void, badge?: number) => (
    <Pressable accessibilityRole="button" accessibilityLabel={label}
      onPress={onPress}
      style={{ width: 44, height: 44, borderRadius: 22,
        alignItems: 'center', justifyContent: 'center',
        backgroundColor: badge ? colors.purple : colors.purpleTint }}>
      <Text style={{ fontFamily: fonts.bold,
        color: badge ? colors.surface : colors.purple,
        fontSize: layout.month }}>{glyph}</Text>
      {badge ? (
        <View style={{ position: 'absolute', top: -2, right: -2,
          minWidth: 18, height: 18, borderRadius: 9,
          backgroundColor: colors.maroon, alignItems: 'center',
          justifyContent: 'center', paddingHorizontal: 4 }}>
          <Text style={{ fontFamily: fonts.bold,
            color: colors.surface, fontSize: layout.small }}>
            {badge}
          </Text>
        </View>
      ) : null}
    </Pressable>
  );
  const addSignup = async () => {
    if (!addShelter) { setAddError('Pick a shelter first.'); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(addDate.trim())) {
      setAddError('Enter the Signup date as YYYY-MM-DD.'); return;
    }
    setAddBusy(true); setAddError(undefined); setAddNotice(undefined);
    try {
      const shift = await api.createShift({
        shelter_id: addShelter.id, date: addDate.trim(),
        ...(addMeals.trim() ? { meals_needed: Number(addMeals) } : {}),
      });
      const [y, m] = (shift.date ?? addDate.trim()).split('-').map(Number);
      if (y && m) setMonth({ y, m: m - 1 });
      setAddNotice(`Signup added for ${formatDate(shift.date ?? addDate.trim())} at ${addShelter.name}.`);
      setAddDate(''); setAddMeals('');
      await bundle.reload();
    } catch (e) {
      setAddError(e instanceof Error ? e.message : 'Could not add that Signup.');
    } finally { setAddBusy(false); }
  };
  const sheet = (open: boolean, close: () => void,
    title: string, children: React.ReactNode) => (
    <Modal visible={open} transparent animationType="slide"
      onRequestClose={close}>
      <Pressable accessibilityLabel="Close" onPress={close}
        style={{ flex: 1, backgroundColor: 'rgba(33,22,49,0.45)',
          justifyContent: 'flex-end' }}>
        <Pressable onPress={() => undefined} accessibilityViewIsModal
          accessibilityLabel={title}
          style={{ backgroundColor: colors.surface,
            borderTopLeftRadius: 20, borderTopRightRadius: 20,
            padding: layout.pad, maxHeight: '85%' }}>
          <ScrollView>
            <View style={{ gap: layout.gap * 1.5 }}>
              <Text style={{ fontFamily: fonts.bold,
                color: colors.text, fontSize: layout.title }}>
                {title}
              </Text>
              {children}
            </View>
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
  const chipRow = (options: [string, string][],
    selected: string[], onToggle: (v: string) => void) => (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap',
      gap: layout.gap }}>
      {options.map(([value, label]) => (
        <Chip key={value} label={label}
          selected={selected.includes(value)}
          onPress={() => onToggle(value)} />
      ))}
    </View>
  );
  const sectionLabel = (text: string) => (
    <Text style={{ fontFamily: fonts.bold, color: colors.maroon,
      fontSize: layout.eyebrow, letterSpacing: 0.8,
      textTransform: 'uppercase' }}>{text}</Text>
  );
  const plusRow = (label: string, hint: string,
    onPress: () => void) => (
    <Pressable accessibilityRole="button" accessibilityLabel={label}
      onPress={onPress}
      style={{ minHeight: 52, justifyContent: 'center',
        paddingVertical: layout.gap,
        borderBottomWidth: 1, borderBottomColor: colors.purpleTint }}>
      <Text style={{ fontFamily: fonts.bold, color: colors.text,
        fontSize: layout.small * 1.15 }}>{label}</Text>
      <Text style={{ fontFamily: fonts.regular, color: colors.muted,
        fontSize: layout.small }}>{hint}</Text>
    </Pressable>
  );

  return (
    <Screen ref={screenRef}
      onRefresh={() => { void bundle.reload(); void monthsState.reload(); }}
      refreshing={bundle.refreshing}>
      {/* Breathing space at top, inside the scroll content so it
          scrolls away — not a fixed header band (Kamal, Dec 25). */}
      <View style={{ flexDirection: 'row', alignItems: 'center',
        gap: layout.gap, paddingTop: layout.gap * 1.6 }}>
        <Text style={{ flex: 1, fontFamily: fonts.bold,
          color: colors.text, fontSize: layout.title * 1.35 }}>Signups</Text>
        {circleButton('Add', '+', () => setPlusOpen(true))}
        {circleButton('Filter and sort', '≡', () => setFilterOpen(true),
          appliedCount || undefined)}
      </View>
      {/* Month pager: forward into coming months, back into
          history. Smaller month label (Kamal, Dec 25). */}
      <View style={{ flexDirection: 'row', alignItems: 'center',
        gap: layout.gap }}>
        <Pressable accessibilityRole="button" disabled={prevDisabled}
          accessibilityState={{ disabled: prevDisabled }}
          accessibilityLabel={prevTarget
            ? `Previous month with matching Signups, ${monthLabel(prevTarget)}`
            : 'Previous month'}
          onPress={() => stepMonth(-1)}
          style={{ width: 44, height: 44, borderRadius: 22,
            alignItems: 'center', justifyContent: 'center',
            opacity: prevDisabled ? 0.35 : 1,
            backgroundColor: colors.purpleTint }}>
          <Text style={{ fontFamily: fonts.bold, color: colors.purple,
            fontSize: layout.month }}>‹</Text>
        </Pressable>
        <Text numberOfLines={1} style={{ flex: 1, textAlign: 'center',
          fontFamily: fonts.bold, color: colors.text,
          fontSize: layout.month }}>
          {MONTH_SHORT[month.m]} {month.y}
        </Text>
        {circleButton('Sort', '⇅', () => setFilterOpen(true))}
        {!isCurrentMonth ? (
          <Chip label="Today"
            onPress={() => setMonth({ y: curY, m: curM - 1 })} />
        ) : null}
        <Pressable accessibilityRole="button" disabled={nextDisabled}
          accessibilityState={{ disabled: nextDisabled }}
          accessibilityLabel={nextTarget
            ? `Next month with matching Signups, ${monthLabel(nextTarget)}`
            : 'Next month'}
          onPress={() => stepMonth(1)}
          style={{ width: 44, height: 44, borderRadius: 22,
            alignItems: 'center', justifyContent: 'center',
            opacity: nextDisabled ? 0.35 : 1,
            backgroundColor: colors.purpleTint }}>
          <Text style={{ fontFamily: fonts.bold, color: colors.purple,
            fontSize: layout.month }}>›</Text>
        </Pressable>
      </View>
      {skipCaption ? (
        <Text style={{ textAlign: 'center', fontFamily: fonts.regular,
          color: colors.muted, fontSize: layout.small }}>
          {skipCaption}
        </Text>
      ) : null}
      {/* Only applied filters show, each with × to remove just
          that one. Nothing applied = no chip row at all. */}
      {appliedChips.length ? (<>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap',
          gap: layout.gap }}>
          {appliedChips.map((chip) => (
            <Chip key={chip.key} label={`${chip.label} ×`} selected
              onPress={chip.remove} />
          ))}
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center',
          gap: layout.gap }}>
          <Text style={{ flex: 1, fontFamily: fonts.regular,
            color: colors.muted, fontSize: layout.small }}>
            matching {matchMode === 'all' ? 'all' : 'any'}
          </Text>
          <TextLink title="Clear all" onPress={clearFilters} />
        </View>
      </>) : null}
      {targetError ? <Notice message={targetError} tone="error" /> : null}
      {filtersUpdating && !showListLoading ? (
        <View accessibilityRole="progressbar"
          accessibilityLabel="Updating matching months"
          style={{ flexDirection: 'row', alignItems: 'center',
            gap: layout.gap }}>
          <ActivityIndicator color={colors.purple} size="small" />
          <Text style={{ fontFamily: fonts.regular,
            color: colors.muted, fontSize: layout.small }}>
            Updating matching months…
          </Text>
        </View>
      ) : null}
      {!showListLoading && !bundle.error ? (
        <ResultCount>
          {visible.length + visibleParties.length}{' '}
          {visible.length + visibleParties.length === 1 ? 'Signup' : 'Signups'}{' '}
          in {MONTH_NAMES[month.m]} {month.y}
          {appliedCount ? ' matching filters' : ''}
        </ResultCount>
      ) : null}
      {showListLoading ? (
        <Loading label={firstMatchPending
          ? 'Finding the first month with Signups needing a family…'
          : 'Loading Signups for '
            + `${MONTH_NAMES[month.m]} ${month.y}…`} />
      )
        : bundle.error ? <ErrorState message={bundle.error} onRetry={bundle.reload} />
        : visible.length === 0 && visibleParties.length === 0
          ? (
            <EmptyState
              title={appliedCount
                ? 'No Signups match these filters'
                : `No signups in ${MONTH_NAMES[month.m]} ${month.y}`}
              message={appliedCount
                ? 'Try removing a filter above, or page to another month.'
                : isPastMonth
                  ? 'Nothing was scheduled this month. Page forward to see later Signups.'
                  : 'New Signups are generated about 12 weeks ahead. Page back for history.'}
              actionTitle={appliedCount ? 'Clear filters'
                : isCurrentMonth ? undefined : 'Back to this month'}
              onAction={appliedCount ? clearFilters
                : isCurrentMonth ? undefined
                  : () => setMonth({ y: curY, m: curM - 1 })} />
          )
          : (<>
              {visible.slice(0, Math.max(showCount,
                visible.findIndex(isTarget) + 1)).map((s) => {
                const card = (
                  <SignupCard s={s} extras={extrasFor(s)}
                    canManage={canManage(s.shelter?.id)}
                    canManageShelter={canManage}
                    isHost={Boolean(user?.family_id && s.cook_family?.id
                      && String(user.family_id) === String(s.cook_family.id))}
                    isDelivery={Boolean(user?.family_id && s.delivery_family?.id
                      && String(user.family_id) === String(s.delivery_family.id))}
                    isVolunteer={isVolunteer} memberNames={memberNames}
                    myFamilyName={data?.family?.name}
                    highlighted={isTarget(s)}
                    onDone={bundle.reload} />
                );
                if (!isTarget(s)) {
                  return <React.Fragment key={String(s.id)}>{card}</React.Fragment>;
                }
                return (
                  <View key={String(s.id)}
                    accessibilityLabel="Signup from Sewa Feed"
                    onLayout={(e) => {
                      const key = `${targetShiftId}:${route?.params?.resetAt ?? ''}`;
                      if (scrolledFor.current === key) return;
                      scrolledFor.current = key;
                      const y = e.nativeEvent.layout.y;
                      setTimeout(() => screenRef.current
                        ?.scrollToOffset(y - layout.gap * 2), 60);
                    }}
                    style={{ borderWidth: 2, borderColor: colors.goldBright,
                      borderRadius: 22, padding: layout.gap / 2,
                      backgroundColor: colors.goldTint, gap: layout.gap / 2 }}>
                    <Text style={{ fontFamily: fonts.bold,
                      color: colors.maroon, fontSize: layout.small }}>
                      From Sewa Feed
                    </Text>
                    {card}
                  </View>
                );
              })}
              {visibleParties.map((p) => (
                <PartyOnlyCard key={String(p.id)} party={p}
                  isVolunteer={isVolunteer} onDone={bundle.reload} />
              ))}
              {visible.length > showCount ? (
                <Button variant="secondary"
                  title={`Show more Signups (${visible.length - showCount} more)`}
                  onPress={() => setShowCount(showCount + 30)} />
              ) : null}
            </>)}
      {sheet(plusOpen, () => { setPlusOpen(false); setPlusMode('menu'); },
        plusMode === 'add' ? 'Add a signup'
          : plusMode === 'generate' ? 'Generate signups' : 'Add', (<>
        {plusMode === 'menu' ? (<>
        {plusRow('Host a signup', 'Cook for an open Signup',
          () => {
            setPlusOpen(false);
            setMonth({ y: curY, m: curM - 1 });
            setNeedsSel(['needs_host']);
          })}
        {plusRow('Sign up to deliver', 'Pick up and deliver meals',
          () => {
            setPlusOpen(false);
            setMonth({ y: curY, m: curM - 1 });
            setNeedsSel(['needs_delivery']);
          })}
        {isOrganizer ? (<>
          {plusRow('Add a signup', 'Create one Signup for a shelter',
            () => setPlusMode('add'))}
          {plusRow('Generate signups',
            'Next 12 weeks for all shelters',
            () => setPlusMode('generate'))}
        </>) : null}
        </>) : plusMode === 'add' ? (<>
          <ShelterPicker
            shelters={(organizerShelters.data ?? []).filter(
              (sh) => sh.is_active !== false && canManage(sh.id))}
            selectedId={addShelter?.id}
            onSelect={setAddShelter} />
          <TextField required label="Date (YYYY-MM-DD)" value={addDate}
            onChangeText={setAddDate} autoCapitalize="none"
            placeholder="2026-12-27" />
          <TextField label="Meals needed (optional, defaults to shelter)"
            value={addMeals} onChangeText={setAddMeals}
            keyboardType="number-pad" />
          {addNotice ? <Notice message={addNotice} tone="success" /> : null}
          {addError ? <Notice message={addError} tone="error" /> : null}
          <Button title="Add Signup" loading={addBusy}
            onPress={() => void addSignup()} />
          <Button title="Back" variant="ghost"
            onPress={() => setPlusMode('menu')} />
        </>) : (<>
          <GenerateSignupsButton onDone={() => bundle.reload()} />
          <Button title="Back" variant="ghost"
            onPress={() => setPlusMode('menu')} />
        </>)}
      </>))}
      {sheet(filterOpen, () => setFilterOpen(false),
        'Filter & sort', (<>
          {sectionLabel('Match')}
          {chipRow([['all', 'All filters (AND)'],
            ['any', 'Any filter (OR)']], [matchMode],
            (v) => setMatchMode(v as 'all' | 'any'))}
          {sectionLabel('Needs / status')}
          {chipRow(NEEDS_OPTIONS, needsSel,
            (v) => toggleIn(needsSel, v as NeedsKey, setNeedsSel))}
          {sectionLabel('Mine')}
          {chipRow(MINE_OPTIONS, mineSel,
            (v) => toggleIn(mineSel, v as MineKey, setMineSel))}
          {sectionLabel('When')}
          {chipRow(WHEN_OPTIONS, whenSel,
            (v) => toggleIn(whenSel, v as WhenKey, setWhenSel))}
          {shelters.length > 1 ? (<>
            {sectionLabel('Shelter')}
            {chipRow(shelters, shelterSel,
              (v) => toggleIn(shelterSel, v, setShelterSel))}
          </>) : null}
          {sectionLabel('Sort by')}
          {chipRow(SORT_OPTIONS, [sortKey],
            (v) => setSortKey(v as SortKey))}
          {chipRow([['asc', sortKey === 'date'
            ? 'Soonest first ↑' : 'Ascending ↑'],
            ['desc', sortKey === 'date'
              ? 'Latest first ↓' : 'Descending ↓']], [sortDir],
            (v) => setSortDir(v as 'asc' | 'desc'))}
          <View style={{ flexDirection: 'row', gap: layout.gap }}>
            <View style={{ flex: 1 }}>
              <Button variant="secondary" title="Clear all"
                onPress={clearFilters} />
            </View>
            <View style={{ flex: 1 }}>
              <Button title="Show results"
                onPress={() => setFilterOpen(false)} />
            </View>
          </View>
        </>))}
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
  const [claimQty, setClaimQty] = useState<Record<string, string>>({});
  const myFamily = useAsync(
    () => api.myFamily().catch(() => undefined), []);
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
      setNotice(`Added “${item.name}” to the menu list and selected it for this Signup. Tap Save to confirm.`);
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
    if (!shiftId) { setError('Open this from your Signup to choose its menu.'); return; }
    if (!current.length && !custom.trim()) {
      setError('Pick at least one menu item, or write your own menu.'); return;
    }
    if (custom.trim() && !(Number(customServes) > 0)) {
      setError('How many meals does your menu serve each time? This is required.');
      return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const saved = await api.setSignupMenu(shiftId, {
        menu_item_ids: current, custom_menu: custom.trim() || undefined,
        custom_serves: custom.trim() ? Number(customServes) : undefined,
      });
      setSelected((saved.menu_items ?? []).map(String));
      setCustom('');
      setNotice(`Menu saved: ${(saved.menu_names ?? []).join(', ')}. It now shows on your Signup and invite card.`);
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
      <Text style={typography.title}>Menu for your Signup</Text>
      {shift.data ? (
        <Text style={typography.body}>
          {formatDate(shift.data.date)} · {shift.data.shelter?.name ?? 'Signup'}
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
      {shift.data && shiftId ? (
        <Card>
          <Text style={typography.heading}>Menu and supplies</Text>
          <Text style={typography.small}>
            {shift.data.menu_mode === 'in_app'
              ? 'Menu and supplies are set in the app. Contributors can claim supplies below.'
              : shift.data.menu_mode === 'outside_app'
                ? 'The host is handling menu and supplies outside the app.'
                : 'The host has not decided yet. No menu is set automatically.'}
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            <Chip label="Set menu in the app"
              selected={shift.data.menu_mode === 'in_app'}
              onPress={() => void api.setSignupMenu(shiftId,
                { menu_mode: 'in_app' })
                .then(() => shift.reload())
                .catch((e) => setError(e instanceof Error
                  ? e.message : 'Only the host can decide this.'))} />
            <Chip label="Handle outside the app"
              selected={shift.data.menu_mode === 'outside_app'}
              onPress={() => void api.setSignupMenu(shiftId,
                { menu_mode: 'outside_app' })
                .then(() => shift.reload())
                .catch((e) => setError(e instanceof Error
                  ? e.message : 'Only the host can decide this.'))} />
          </View>
          {shift.data.payment_handles ? (
            <Text style={typography.body}>
              {`Pay ${shift.data.payment_handles.host_family} for supplies`
                + (shift.data.payment_handles.display_name
                  ? ` (${shift.data.payment_handles.display_name})` : '')
                + [shift.data.payment_handles.zelle
                    ? `\nZelle: ${shift.data.payment_handles.zelle}` : '',
                   shift.data.payment_handles.venmo
                    ? `\nVenmo: ${shift.data.payment_handles.venmo}` : '',
                   shift.data.payment_handles.paypal
                    ? `\nPayPal: ${shift.data.payment_handles.paypal}` : '',
                  ].join('')}
            </Text>
          ) : shift.data.contribute_cta ? (
            <Text style={typography.small}>
              {shift.data.contribute_cta.message}
            </Text>
          ) : null}
        </Card>
      ) : null}
      {shift.data?.menu_mode === 'in_app'
        && shift.data.supplies_checklist?.length && shiftId ? (
        <Card>
          <Text style={typography.heading}>Claim supplies</Text>
          <Text style={typography.small}>
            Claim part or all of a line. First come, first listed.
          </Text>
          {shift.data.supplies_checklist.map((line) => (
            <View key={line.key} style={{ gap: 4 }}>
              <Text style={typography.body}>{line.label}</Text>
              {(line.claims ?? []).map((c) => (
                <View key={c.id}
                  style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                  <Text style={typography.small}>
                    {`${c.family_name}${c.quantity ? ` · ${c.quantity}` : ''}`
                      + (c.status === 'brought' ? ' · brought' : '')}
                  </Text>
                  {String(c.family_id) === String(myFamily.data?.id) ? (<>
                    {c.status !== 'brought' ? (
                      <TextLink title="Brought" onPress={() => void api
                        .supplyClaimAction(shiftId, c.id, 'brought')
                        .then(() => shift.reload())
                        .catch((e) => setError(e instanceof Error
                          ? e.message : 'Could not update claim.'))} />
                    ) : null}
                    <TextLink title="Release" onPress={() => void api
                      .supplyClaimAction(shiftId, c.id, 'release')
                      .then(() => shift.reload())
                      .catch((e) => setError(e instanceof Error
                        ? e.message : 'Could not release claim.'))} />
                  </>) : null}
                </View>
              ))}
              {shift.data?.is_team_member ? (
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  <View style={{ flex: 1 }}>
                    <TextField label="Quantity you will bring"
                      value={claimQty[line.key] ?? ''}
                      placeholder="e.g. 2 kg, half, 10 trays"
                      onChangeText={(v) => setClaimQty(
                        (q) => ({ ...q, [line.key]: v }))} />
                  </View>
                  <Button title="Claim" variant="secondary"
                    onPress={() => void api.claimSupply(
                      shiftId, line.key, claimQty[line.key] ?? '')
                      .then(() => shift.reload())
                      .catch((e) => setError(e instanceof Error
                        ? e.message : 'Could not claim supplies.'))} />
                </View>
              ) : null}
            </View>
          ))}
        </Card>
      ) : null}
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
                  label={current.includes(String(m.id)) ? 'Selected — tap to remove' : 'Select for this Signup'}
                  onPress={() => toggle(String(m.id))} />
              </Card>))}
      {showAdd ? (
        <Card>
          <Text style={typography.heading}>Add a menu item</Text>
          <Text style={typography.small}>
            Saved to the menu list for everyone to reuse.
          </Text>
          <TextField required label="Item name" value={newName} onChangeText={setNewName}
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
          <TextField required label="Serves about how many meals each time?"
            value={newServes}
            onChangeText={setNewServes} keyboardType="numeric"
            hint="Quantities below are for making it once; the app scales them to the Signup's meals." />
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
          <Button title="Add and select for this Signup" variant="secondary"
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
        <TextField required label="Serves about how many meals each time?"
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

/** Version + over-the-air update check. Most fixes arrive OTA
 * on this build's channel; no store update needed. */
function ReleaseCard() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | undefined>();
  const [downloaded, setDownloaded] = useState(false);
  return (
    <Card>
      <Text style={typography.heading}>App version</Text>
      <Text style={typography.small}>
        {`Version ${APP_VERSION} · `
          + (TRACK_LABEL[RELEASE_TRACK] ?? RELEASE_TRACK)}
      </Text>
      <Text style={typography.small}>
        Most updates arrive automatically in the background, with
        no app-store update. You can also check now.
      </Text>
      <Button title="Check for updates" variant="secondary"
        loading={busy}
        onPress={() => void (async () => {
          setBusy(true); setMessage(undefined);
          const result = await checkForOtaUpdate();
          setMessage(result.message);
          setDownloaded(result.kind === 'downloaded');
          setBusy(false);
        })()} />
      {downloaded ? (
        <Button title="Restart now to apply update"
          onPress={() => void restartForUpdate()} />
      ) : null}
      {message ? <Notice message={message} /> : null}
    </Card>
  );
}

export function ProfilePrivacyScreen() {
  const navigation = useNav();
  const {
    user, signOut, currentProgram, isSupervisor, isCoordinator,
    isVolunteer, hasFamily, rolePrograms, viewMode, setViewMode,
    actualIsOrganizer, actualIsSupervisor, refreshSession,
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
      <ProfilePictureCard
        name={user?.name ?? 'Annalakshmi volunteer'}
        pictureUrl={user?.profile_picture_url}
        onChanged={refreshSession} />
      <OnboardingResumeCard />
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
      {actualIsOrganizer ? (
        <Card>
          <Text style={typography.heading}>View</Text>
          <Text style={typography.small}>
            {viewMode === 'volunteer'
              ? 'You are seeing the simple volunteer view. '
                + 'Your organizer access is unchanged.'
              : 'See exactly what volunteers see, without '
                + 'losing organizer access.'}
          </Text>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            <Chip label="Organizer view"
              selected={viewMode === 'organizer'}
              onPress={() => setViewMode('organizer')} />
            <Chip label="Volunteer view"
              selected={viewMode === 'volunteer'}
              onPress={() => setViewMode('volunteer')} />
          </View>
          {actualIsSupervisor ? (
            <Button title="Program settings" variant="secondary"
              onPress={() => navigation.navigate('ProgramSettings')} />
          ) : null}
        </Card>
      ) : null}
      {rolePrograms.length ? <ProgramSwitcher /> : null}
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
                  </>))
            : (
              <Text style={typography.small}>
                No family profile on this account.
                {' Add your family to volunteer.'}
              </Text>
            )}
          {hasFamily
            && !(family.data?.members ?? []).some((m) => m.is_minor
              && m.phone && user?.phone
              && m.phone.replace(/\D/g, '')
                === user.phone.replace(/\D/g, ''))
            ? <FamilyInviteShareCard /> : null}
          {hasFamily ? (<>
            <ListRow title="My privacy choices"
              subtitle="Hide my number, do not tag me. Only you can change these."
              onPress={() => navigation.navigate('FamilyProfile',
                { section: 'privacy' })} />
            <ListRow title="WhatsApp messages"
              subtitle={whatsapp.loading ? 'Loading…'
                : whatsapp.error ? "Couldn't load. Tap to check."
                : whatsapp.data?.enabled
                  ? 'On. Sign-in codes always arrive.'
                  : 'Off. Sign-in codes still arrive.'}
              onPress={() => navigation.navigate('FamilyProfile',
                { section: 'whatsapp' })} />
            <ListRow title="Family details"
              subtitle="Family name, home address"
              onPress={() => navigation.navigate('FamilyProfile',
                { section: 'family' })} />
            <ListRow title="Family members / Add member"
              subtitle="Members, children under 18, add a member"
              onPress={() => navigation.navigate('FamilyProfile',
                { section: 'members' })} />
          </>) : (
            <Button title="Add a family to volunteer"
              onPress={() => navigation.navigate('JoinProgram')} />
          )}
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
                      there, or pick an open Signup yourself. An
                      your family picks its main shelter and turns
                      auto-scheduling on or off.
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
                          ? ' · main shelter'
                          : '')} />
                  ))}
            <Button title={joined.length
                ? 'Join or leave shelters' : 'Join a shelter'}
              onPress={() => navigation.navigate(
                isVolunteer ? 'MyShelters' : 'JoinProgram')} />
          </Card>
          {isVolunteer ? (
            <AutoSchedulingStatusCard
              info={family.data?.auto_scheduling}
              mainShelterId={mainMapping
                ? String(mainMapping.shelter_id) : undefined}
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
                    {plural(totals.service_records, 'Signup', 'Signups')} served ·{' '}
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
          <TextLink title="My upcoming Signups"
            onPress={() => navigation.navigate('Tabs',
              { screen: 'Shifts', params: { filter: 'mine' } })} />
        </Card>
      ) : null}
      <TextLink title="Change phone number (WhatsApp verified)"
        onPress={() => navigation.navigate('PhoneChange')} />
      {isSupervisor ? (<>
        <TextLink title="WhatsApp / Facebook / Instagram settings"
          onPress={() => navigation.navigate('ChannelSettings')} />
      </>) : null}
      <ReleaseCard />
      <TextLink danger title="Sign out" onPress={async () => {
        if (await confirmAction('Sign out?', 'You will need a WhatsApp code to sign in again.', 'Sign out')) {
          void signOut();
        }
      }} />
    </Screen>
  );
}
