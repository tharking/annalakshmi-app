import React, { useEffect, useRef, useState } from 'react';
import { SignupAttendanceCard } from './VolunteerHoursScreen';
import { Image, Pressable, Share, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { Id, Shift, SignupRowArea } from '../api/types';
import {
  Button, Card, Chip, confirmAction, ErrorState, ListRow, Loading, Notice,
  RoleTiles, Screen, TextField, TextLink,
} from '../components/ui';
import { FamilyAvatar } from '../components/ProfilePicture';
import { FamilyLink, ShelterLink } from '../components/EntityLinks';
import { InviteHistory } from '../components/InviteHistory';
import { ActionItemsList } from '../components/ActionItems';
import { SubstituteCard } from '../components/SubstituteCard';
import { HostPlanCard } from '../components/HostPlanCard';
import { TeamInviteCard } from '../components/TeamInviteCard';
import { MessageTeamCard } from '../components/MessageTeamCard';
import { SignupRows, attentionCount } from '../components/SignupRows';
import { SewaFeed } from '../components/SewaFeed';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type {
  MainStackParamList, SignupSection,
} from '../navigation/types';
import { colors, fonts, typography } from '../theme';
import { displayName } from '../utils/displayName';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { inviteShareBlurb } from '../utils/inviteShareBlurb';
import { shareOrCopy } from '../utils/share';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/**
 * One Signup landing page (Kamal, Dec 28 2026): if one page is
 * too much, a detail landing that takes you to subpages for
 * changes, with deep links straight to the action subpage.
 *
 * Every View Signup link lands here for the exact Signup
 * (linked shelters resolve to the primary). A section deep link
 * (alerts, push, WhatsApp/inbox, Feed, shelter, history) opens
 * that subpage on top, so back returns to this landing.
 * Subpages: People & roles, Menu & supplies, Contributions,
 * Invites, Invite/assign (organizer), Delivery,
 * Photos, Thank-you post (organizer).
 */

const stageLabel = (s: Shift) => s.lifecycle_label
  ?? (s.lifecycle_stage === 'unassigned' ? 'Needs a family'
    : s.lifecycle_stage === 'confirmed' ? 'Confirmed'
    : s.lifecycle_stage === 'waiting_for_pics'
      ? 'Needs pics / details'
    : s.lifecycle_stage === 'ready_for_post' ? 'Ready for post'
    : s.lifecycle_stage === 'completed' ? 'Completed'
    : s.lifecycle_stage === 'cancelled' ? 'Cancelled' : 'Signup');

function useShift(shiftId: Id) {
  const shift = useAsync(() => api.shift(shiftId), [String(shiftId)]);
  // Subpages edit the Signup; refresh the landing on return.
  const first = useRef(true);
  useFocusEffect(React.useCallback(() => {
    if (first.current) { first.current = false; return; }
    void shift.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []));
  return shift;
}

function Header({ s, canManage = false }: { s: Shift; canManage?: boolean }) {
  const linked = s.linked_shifts ?? s.group?.linked_shifts ?? [];
  const names = [s.shelter?.name ?? s.shelter_name ?? 'Signup',
    ...linked.map((g) => g.name)];
  const total = s.total_meals ?? s.group?.total_meals
    ?? s.meals_needed;
  return (
    <Card>
      <Text style={typography.small}>
        {formatDate(s.date)}
        {s.start_time ? ` · ${formatTime(s.start_time)}` : ''}
        {total ? ` · ${total} meals${linked.length ? ' total' : ''}` : ''}
      </Text>
      <ShelterLink shelterId={s.shelter?.id}
        name={names.join(' + ')} textStyle={typography.title} />
      {linked.length ? linked.map((g) => (
        <ShelterLink key={String(g.shelter_id ?? g.name)}
          shelterId={g.shelter_id} name={g.name}
          subtitle={`${g.meals_needed} meals`} />
      )) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={s.cancellation_label
          ?? s.completion_label
          ?? (canManage && s.past_unfilled
          ? s.past_unfilled.label
          : s.lifecycle_stage === 'cancelled' && s.cancel_reason_label
            ? `Cancelled · ${s.cancel_reason_label}`
            : String(s.date) < localTodayISO()
              && (!s.cook_family || !s.delivery_family)
              && s.lifecycle_stage !== 'completed'
              && s.lifecycle_stage !== 'cancelled'
              && s.lifecycle_stage !== 'ready_for_post'
              ? `Past · no ${!s.cook_family && !s.delivery_family
                ? 'host/delivery' : !s.cook_family ? 'host'
                : 'delivery'} found`
              : stageLabel(s))} />
        {s.thank_you_no_pics
          ? <Chip label="No pics — text thank-you" /> : null}
        {s.is_team_member ? <Chip label="Your family is on this Signup" /> : null}
        {s.host_is_test_family ? <Chip label="Test family" /> : null}
      </View>
      <RoleTiles
        cook={{
          label: 'Host', familyId: s.cook_family?.id,
          emptyLabel: String(s.date) < localTodayISO() ? 'No host found' : 'Needs host',
          name: s.cook_family
            ? displayName(s.cook_family.name, 'host family') : undefined,
          avatar: s.cook_family ? (
            <FamilyAvatar
              name={displayName(s.cook_family.name, 'host family')}
              avatarUrl={s.cook_family.avatar_url} size={32} />
          ) : undefined,
        }}
        delivery={{
          label: 'Delivery', familyId: s.delivery_family?.id,
          emptyLabel: String(s.date) < localTodayISO() ? 'No delivery found' : 'Needs delivery',
          name: s.delivery_family
            ? displayName(s.delivery_family.name, 'delivery family')
            : undefined,
          avatar: s.delivery_family ? (
            <FamilyAvatar
              name={displayName(s.delivery_family.name, 'delivery family')}
              avatarUrl={s.delivery_family.avatar_url} size={32} />
          ) : undefined,
        }} />
      {linked.length ? (
        <Text style={typography.small}>
          One grouped Signup: {[
            `${names[0]} (${s.meals_needed ?? 0})`,
            ...linked.map((g) => `${g.name} (${g.meals_needed})`),
          ].join(' + ')} — one menu, one grouped Signup, one pickup.
        </Text>
      ) : null}
      {s.shelter?.address ? (
        <Text style={typography.small}>
          {s.shelter.name}: {s.shelter.address}
          {s.shelter.notes ? `\n${s.shelter.notes}` : ''}
        </Text>
      ) : null}
    </Card>
  );
}

export function SignupDetailScreen({ route }: {
  route: { params: { shiftId: Id; section?: SignupSection } };
}) {
  const navigation = useNavigation<Nav>();
  const { isOrganizer, organizerShelterIds, user, currentProgram } = useAuth();
  const { shiftId, section } = route.params;
  const [showMessage, setShowMessage] = useState(false);
  const shift = useShift(shiftId);
  const s = shift.data;
  const myOffers = useAsync(() => api.myOffers().catch(() => []), []);
  const openedSection = useRef<string | undefined>(undefined);

  // Linked shelter id -> primary Signup landing, same section.
  useEffect(() => {
    if (s?.primary_shift_id
      && String(s.primary_shift_id) !== String(shiftId)) {
      navigation.setParams({
        shiftId: s.primary_shift_id, section,
      });
    }
  }, [s?.primary_shift_id, shiftId, section, navigation]);

  const canManage = Boolean(isOrganizer && s?.shelter?.id
    && (organizerShelterIds.length === 0
      || organizerShelterIds.map(String).includes(String(s.shelter.id))));
  const isHost = Boolean(s?.cook_family && user?.family_id
    && String(s.cook_family.id) === String(user.family_id));
  const isPast = s?.date ? String(s.date) < localTodayISO() : false;
  const stage = s?.lifecycle_stage;

  const [shareNote, setShareNote] = useState<string | undefined>();
  const shareInvite = async (data: Shift) => {
    try {
      const link = await api.shareShiftInviteLink(
        data.primary_shift_id ?? data.id);
      const result = await shareOrCopy(inviteShareBlurb({
        shelterName: data.shelter?.name ?? data.shelter_name
          ?? 'the shelter',
        date: data.date,
        meals: data.meals_needed ?? 0,
        hostOpen: !data.cook_family,
        deliveryOpen: !data.delivery_family,
        url: link.url,
      }));
      setShareNote(result === 'copied'
        ? 'Invitation copied. Paste it anywhere to share.'
        : result === 'failed'
          ? 'Sharing did not open. Try again.' : undefined);
    } catch {
      setShareNote('The invitation link was not created.');
    }
  };

  const openSection = (target: SignupSection, data: Shift) => {
    const id = data.primary_shift_id ?? data.id;
    if (target === 'people') {
      navigation.navigate('SignupPeople', { shiftId: id });
    } else if (target === 'menu' || target === 'supplies') {
      navigation.navigate('MenuSupplies',
        { shiftId: id, section: target });
    } else if (target === 'contributions') {
      navigation.navigate('SignupContributions', { shiftId: id });
    } else if (target === 'invites') {
      if (canManage) navigation.navigate('ShiftManage', { shiftId: id });
      else if (isHost) void shareInvite(data);
      else navigation.navigate('SignupPeople', { shiftId: id });
    } else if (target === 'shelters') {
      navigation.navigate('SignupShelters', { shiftId: id });
    } else if (target === 'substitute') {
      navigation.navigate('SignupPeople', { shiftId: id });
    } else if (target === 'cooking') {
      navigation.navigate('SignupCooking', { shiftId: id });
    } else if (target === 'delivery') {
      navigation.navigate('SignupDelivery', { shiftId: id });
    } else if (target === 'wrapup') {
      navigation.navigate('CompleteSignup', { shiftId: id });
    } else if (target === 'photos') {
      navigation.navigate('PhotoUpload', {
        shiftId: id,
      });
    } else if (target === 'post') {
      if (canManage) {
        // The one editor, same as the queue Ready card. Waiting
        // Signups can prepare the draft there; share / mark
        // completed open once ready. Completed opens read-only.
        navigation.navigate('ThankYouPostEditor', { shiftId: id });
      } else {
        navigation.navigate('PhotoUpload', {
          shiftId: id,
        });
      }
    }
  };

  // Deep link to a specific action: open it once, on top of the
  // landing, after the exact Signup (primary) is known.
  useEffect(() => {
    if (!s || !section || section === 'overview') return;
    if (s.primary_shift_id
      && String(s.primary_shift_id) !== String(shiftId)) return;
    const key = `${shiftId}:${section}`;
    if (openedSection.current === key) return;
    openedSection.current = key;
    openSection(section, s);
    // Clear the section so Back lands on a plain detail and a
    // repeat action tap (same section) opens it again.
    navigation.setParams({ section: undefined });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [s, section, shiftId, canManage]);

  if (shift.loading && !s) {
    return <Screen><Loading label="Loading Signup…" /></Screen>;
  }
  if (!s) {
    return (
      <Screen>
        <ErrorState
          message={shift.error ?? 'This Signup could not be loaded.'}
          onRetry={() => void shift.reload()} />
        <Button title="See Signups" variant="secondary"
          onPress={() => navigation.navigate('Tabs',
            { screen: 'Shifts', params: { filter: 'mine' } })} />
      </Screen>
    );
  }

  const needs = attentionCount(s);
  const onRow = (area: SignupRowArea) => {
    const id = s.primary_shift_id ?? s.id;
    if (area === 'people') navigation.navigate('SignupPeople', { shiftId: id });
    else if (area === 'shelters') navigation.navigate('SignupShelters', { shiftId: id });
    else if (area === 'menu_supplies') navigation.navigate('MenuSupplies', { shiftId: id });
    else if (area === 'cooking') navigation.navigate('SignupCooking', { shiftId: id });
    else if (area === 'delivery') navigation.navigate('SignupDelivery', { shiftId: id });
    else if (area === 'pics') navigation.navigate('PhotoUpload', { shiftId: id });
    else if (canManage && stage === 'ready_for_post') {
      navigation.navigate('ThankYouPostEditor', { shiftId: id });
    } else navigation.navigate('CompleteSignup', { shiftId: id });
  };
  const feedSlug = currentProgram?.slug ?? s.shelter?.program_slug;
  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Header s={s} canManage={canManage} />
      <Text style={typography.bodyStrong}>
        {s.viewer_cancelled_invite ? ''
          : needs ? `${needs} thing${needs === 1 ? '' : 's'} need attention`
          : 'All set ✓'}
        {canManage ? ' · Organizer' : isHost ? ' · You are hosting'
          : s.is_team_member ? ' · Your family is on this Signup' : ''}
      </Text>
      {s.completion_source === 'app' ? (
        <Notice message={`Auto-closed by the app after the service day. The host did not need to confirm this Signup.${s.thank_you_no_pics ? ' No pics — the thank-you post uses family names and shelter.' : ''}`} />
      ) : null}
      {s.cancellation_source === 'app' ? (
        <Notice message="Auto-cancelled by the app. No family signed up, so this Signup did not happen." />
      ) : null}
      {s.viewer_cancelled_invite ? (
        <Notice tone="error" message={s.viewer_cancelled_invite.message} />
      ) : null}
      {shareNote ? <Notice message={shareNote} /> : null}
      {!s.viewer_cancelled_invite ? (
        <SignupRows s={s} onRow={onRow} />
      ) : null}
      {(s.is_team_member || canManage) ? (<>
        <Button title="Message your team" variant="secondary"
          onPress={() => setShowMessage((v) => !v)} />
        {showMessage ? <MessageTeamCard s={s} /> : null}
      </>) : null}
      {canManage && s.past_unfilled ? (
        <Card>
          <Text style={typography.heading}>{s.past_unfilled.label}</Text>
          <Text style={typography.small}>
            {s.cook_family
              ? 'A host signed up, so the app auto-closes this after the service day. Complete it now only if you want to review pics and volunteers.'
              : s.past_unfilled.recorded_service
              ? 'Service is recorded, so this will not auto-cancel. Please review and finish recording it.'
              : 'Record the service or assign the family who served before it auto-cancels.'}
          </Text>
          <Button title="Record service"
            onPress={() => openSection('photos', s)} />
          {!s.past_unfilled.recorded_service ? (
            <Button title="Assign" variant="secondary"
              onPress={() => openSection('invites', s)} />
          ) : null}
        </Card>
      ) : null}
      {feedSlug ? (
        <SewaFeed slug={feedSlug} shiftId={s.primary_shift_id ?? s.id}
          heading="Feed — this Signup only"
          emptyText="Activity for this Signup will show here." />
      ) : null}
    </Screen>
  );
}



/** Organizer direct edits (Simplify 4): date, meals per
 * shelter, add any shelter, cancel — no change requests. */
function OrganizerSignupTools({ s, onChanged }: {
  s: Shift; onChanged: () => void;
}) {
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug ?? s.shelter?.program_slug;
  const shelters = useAsync(
    () => (slug ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const [date, setDate] = useState<string | undefined>();
  const [meals, setMeals] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | undefined>();
  const pid = s.primary_shift_id ?? s.id;
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); setNotice(ok); onChanged(); }
    catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'That did not go through.');
    }
  };
  const grouped = [{ shift_id: String(s.id),
      name: s.shelter?.name ?? 'Shelter',
      meals_needed: s.meals_needed ?? 0 },
    ...(s.linked_shifts ?? [])];
  const onSignup = new Set(grouped.map((g) => g.name));
  return (
    <Card>
      <Text style={typography.heading}>Organizer edits</Text>
      <Text style={typography.small}>
        Changes apply directly and notify the team. Hosts
        message organizers outside the app for changes.
      </Text>
      {notice ? <Notice message={notice} /> : null}
      <TextField label="Date (YYYY-MM-DD)"
        value={date ?? String(s.date ?? '')}
        onChangeText={setDate} autoCapitalize="none" />
      <Button title="Save date" variant="secondary"
        onPress={() => void act(
          () => api.organizerEditSignup(pid,
            { date: (date ?? '').trim() }),
          'Date saved. Team notified.')} />
      {grouped.map((g) => (
        <View key={g.shift_id} style={{ gap: 4 }}>
          <TextField label={`${g.name} meals`}
            value={meals[g.shift_id] ?? String(g.meals_needed)}
            onChangeText={(v) => setMeals(
              (m) => ({ ...m, [g.shift_id]: v }))}
            keyboardType="number-pad" />
          <TextLink title={`Save ${g.name} meals`}
            onPress={() => void act(
              () => api.organizerEditSignup(pid, {
                meals_needed: Number(meals[g.shift_id]),
                shelter_shift_id: g.shift_id }),
              'Meals saved. Team notified.')} />
        </View>
      ))}
      <Text style={typography.heading}>Add a shelter</Text>
      {(shelters.data ?? [])
        .filter((sh) => sh.is_active !== false
          && !onSignup.has(sh.name))
        .map((sh) => (
          <TextLink key={String(sh.id)}
            title={`Add ${sh.name}${sh.meals_needed ? ` (${sh.meals_needed} meals)` : ''}`}
            onPress={() => void (async () => {
              if (await confirmAction(`Add ${sh.name}?`,
                `Add ${sh.name} to this Signup? If it has its `
                + 'own Signup that day with no family, it joins '
                + 'this one and its pending invites are cancelled.',
                `Add ${sh.name}`)) {
                await act(
                  () => api.organizerAddShelter(pid, sh.id),
                  `${sh.name} added.`);
              }
            })()} />
        ))}
      <Button title="Cancel Signup" variant="secondary"
        onPress={() => void (async () => {
          if (await confirmAction('Cancel this Signup?',
            'The team will be notified. History and pics stay; '
            + 'this does not delete the Signup.',
            'Cancel Signup')) {
            await act(() => api.organizerCancelSignup(pid),
              'Signup cancelled. Team notified.');
          }
        })()} />
    </Card>
  );
}

/** Shelters row page: one line per shelter, add/unlink here
 * (Kamal, Jan 1 2027: "where is edit or add shelters" — here). */
export function SignupSheltersScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const { isOrganizer, organizerShelterIds, user } = useAuth();
  const shift = useShift(route.params.shiftId);
  const s = shift.data;
  if (shift.loading && !s) return <Screen><Loading /></Screen>;
  if (!s) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={() => void shift.reload()} /></Screen>;
  }
  const canManage = Boolean(isOrganizer && s.shelter?.id
    && (organizerShelterIds.length === 0
      || organizerShelterIds.map(String).includes(String(s.shelter.id))));
  const isHost = Boolean(s.cook_family && user?.family_id
    && String(s.cook_family.id) === String(user.family_id));
  const isPast = String(s.date) < localTodayISO();
  const stage = s.lifecycle_stage;
  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Text style={typography.title}>Shelters</Text>
      <Header s={s} canManage={canManage} />
      {stage !== 'cancelled' ? (
        <Card>
          <Text style={typography.heading}>Shelters on this Signup</Text>
          {[{ shift_id: String(s.id), name: s.shelter?.name ?? 'Shelter',
              meals_needed: s.meals_needed ?? 0 },
            ...(s.linked_shifts ?? [])].map((g) => (
            <View key={g.shift_id} style={{ flexDirection: 'row',
              alignItems: 'center', justifyContent: 'space-between' }}>
              <Text style={typography.small}>
                {g.name} · {g.meals_needed} meals
              </Text>
              {!isPast && (s.linked_shifts?.length ?? 0) > 0
                && (isHost || canManage) ? (
                <Pressable accessibilityRole="button"
                  accessibilityLabel={`Remove ${g.name}`}
                  onPress={() => { void (async () => {
                    if (await confirmAction(`Remove ${g.name}?`,
                      `Remove ${g.name} (${g.meals_needed} meals)? `
                      + 'It becomes its own Signup needing a family. '
                      + 'Organizers will be notified and '
                      + 'volunteer invitations will start for it.',
                      `Remove ${g.name}`)) {
                      await api.unlinkLinkedShift(g.shift_id);
                      await shift.reload();
                    }
                  })(); }}
                  style={{ paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: colors.danger,
                    fontFamily: fonts.semibold }}>Remove</Text>
                </Pressable>
              ) : null}
            </View>
          ))}
          {(!isPast && stage === 'confirmed'
            && (isHost || canManage)
            ? (s.addable_shelters ?? []) : []).map((g) => (
            <View key={g.shift_id} style={{ flexDirection: 'row',
              alignItems: 'center', justifyContent: 'space-between' }}>
              <Text style={typography.small}>
                {g.shelter_name} · {g.meals_needed} meals
              </Text>
              <TextLink title="Add" onPress={() => { void (async () => {
                if (await confirmAction(`Add ${g.shelter_name}?`,
                  `Add ${g.shelter_name} (${g.meals_needed} meals)? `
                  + `Pending invites for ${g.shelter_name} will be `
                  + 'cancelled.', `Add ${g.shelter_name}`)) {
                  await api.linkShift(s.id, g.shift_id);
                  await shift.reload();
                }
              })(); }} />
            </View>
          ))}
          {!isPast && (isHost || canManage)
            && !(s.addable_shelters ?? []).length ? (
            <Text style={typography.small}>
              No other shelter is open to add on this date.
            </Text>
          ) : null}
        </Card>
      ) : null}
      {canManage && stage !== 'cancelled' ? (
        <OrganizerSignupTools s={s}
          onChanged={() => void shift.reload()} />
      ) : null}
    </Screen>
  );
}

/** Cooking row page: where cooking happens + pickup (Ring 2).
 * The old Host plan card lives here now, not on the detail. */
export function SignupCookingScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const shift = useShift(route.params.shiftId);
  const s = shift.data;
  if (shift.loading && !s) return <Screen><Loading /></Screen>;
  if (!s) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={() => void shift.reload()} /></Screen>;
  }
  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Text style={typography.title}>Cooking</Text>
      <Header s={s} />
      <HostPlanCard s={s} onChanged={() => void shift.reload()} />
    </Screen>
  );
}

export function SignupPeopleScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const navigation = useNavigation<Nav>();
  const { isOrganizer, organizerShelterIds, user } = useAuth();
  const shift = useShift(route.params.shiftId);
  const offers = useAsync(() => api.myOffers().catch(() => []), []);
  const [picked, setPicked] = useState<string[]>([]);
  const [friendQ, setFriendQ] = useState('');
  const [friends, setFriends] = useState<{id: Id; name: string}[]>([]);
  const [notice, setNotice] = useState('');
  const [cap, setCap] = useState<string | undefined>();
  const s = shift.data;
  if (shift.loading && !s) return <Screen><Loading /></Screen>;
  if (!s) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={() => void shift.reload()} /></Screen>;
  }
  const canManage = Boolean(isOrganizer && s.shelter?.id
    && (organizerShelterIds.length === 0
      || organizerShelterIds.map(String).includes(String(s.shelter.id))));
  const linked = s.linked_shifts ?? s.group?.linked_shifts ?? [];
  const myOffer = (offers.data ?? []).find((o) =>
    String(o.primary_shift_id ?? o.shift?.id) === String(s.id)
    && o.status === 'accepted');
  const contributorFamilies = Array.from(new Map(
    (s.contributors ?? []).filter((c) => c.family_id && c.role === 'contributor')
      .map((c) => [String(c.family_id), c])).values());
  const toggle = (id: string) => setPicked((cur) =>
    cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]);
  const isHost = Boolean(s.cook_family && user?.family_id
    && String(s.cook_family.id) === String(user.family_id));
  const plan = s.host_plan;
  const pid = s.primary_shift_id ?? s.id;
  const actPeople = async (fn: () => Promise<unknown>,
    ok: string) => {
    try { await fn(); setNotice(ok); await shift.reload(); }
    catch (e) {
      setNotice(e instanceof Error ? e.message
        : 'That did not go through.');
    }
  };
  const removePerson = (familyId: Id, name: string, role: string) => {
    void (async () => {
      if (await confirmAction(`Remove ${name}?`,
        `${name} will be removed as ${role} and notified.`,
        `Remove ${name}`)) {
        await actPeople(
          () => api.removeTeamMember(pid, familyId, role),
          `${name} removed.`);
      }
    })();
  };
  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Text style={typography.title}>People & roles</Text>
      <Header s={s} />
      <Card>
        <Text style={typography.heading}>Contributing</Text>
        {(s.contributors ?? []).length ? (s.contributors ?? []).map(
          (person, i) => (
            <FamilyLink key={`${person.name}-${i}`}
              familyId={person.family_id}
              name={person.family_name ?? person.name}
              avatarUrl={person.avatar_url} size={36}
              subtitle={[person.name, person.role]
                .filter(Boolean).join(' · ')} />
          )) : (
          <Text style={typography.small}>
            Nobody has signed up yet.
          </Text>
        )}
      </Card>
      {(isHost || canManage) && plan ? (
        <Card>
          <Text style={typography.heading}>Open roles</Text>
          <Text style={typography.small}>
            {s.pending_invite_count
              ? `${s.pending_invite_count} invite${s.pending_invite_count === 1 ? '' : 's'} pending. `
              : ''}
            Roles you do not open stay with the host: host
            delivers, no other roles needed.
          </Text>
          <Chip selected={plan.contributors_open}
            label={`Contributor joins ${plan.contributors_open ? 'open' : 'closed'} (${plan.contributor_count} joined${plan.contributor_cap != null ? ` of ${plan.contributor_cap}` : ''})`}
            onPress={() => void actPeople(
              () => api.updateHostPlan(pid,
                { contributors_open: !plan.contributors_open }),
              'Contributor joins updated.')} />
          <Chip selected={plan.delivery_help_needed
            && plan.delivery_open}
            label={`Delivery help ${plan.delivery_help_needed && plan.delivery_open ? 'open' : 'closed'}`}
            onPress={() => {
              const open = !(plan.delivery_help_needed
                && plan.delivery_open);
              void actPeople(
                () => api.updateHostPlan(pid, {
                  delivery_help_needed: open,
                  delivery_open: open }),
                open ? 'Delivery help is open.'
                  : 'Delivery help closed. Host delivers.');
            }} />
          <TextField label="Contributor cap (blank = no cap)"
            value={cap ?? (plan.contributor_cap != null
              ? String(plan.contributor_cap) : '')}
            onChangeText={setCap} keyboardType="number-pad" />
          <Button title="Save cap" variant="secondary"
            onPress={() => void actPeople(
              () => api.updateHostPlan(pid, {
                contributor_cap: (cap ?? '').trim()
                  ? Number(cap) : null }),
              'Contributor cap saved.')} />
          {notice ? <Notice message={notice} /> : null}
          <Text style={typography.heading}>Remove people</Text>
          {contributorFamilies.map((c) => (
            <TextLink key={String(c.family_id)}
              title={`Remove ${c.family_name ?? c.name} (contributor)`}
              onPress={() => removePerson(c.family_id!,
                c.family_name ?? c.name, 'contributor')} />
          ))}
          {s.delivery_family
            && String(s.delivery_family.id)
              !== String(s.cook_family?.id ?? '') ? (
            <TextLink
              title={`Remove ${s.delivery_family.name} (delivery)`}
              onPress={() => removePerson(s.delivery_family!.id!,
                s.delivery_family!.name, 'delivery')} />
          ) : null}
          {canManage && s.cook_family ? (
            <TextLink
              title={`Remove ${s.cook_family.name} (host)`}
              onPress={() => removePerson(s.cook_family!.id!,
                s.cook_family!.name, 'cook')} />
          ) : null}
        </Card>
      ) : null}
      {linked.length ? (
        <Card>
          <Text style={typography.heading}>Grouped shelters</Text>
          <ShelterLink shelterId={s.shelter?.id}
            name={s.shelter?.name ?? 'Signup'}
            subtitle={`${s.meals_needed ?? 0} meals`} />
          {linked.map((g) => (
            <ShelterLink key={String(g.shelter_id ?? g.name)}
              shelterId={g.shelter_id} name={g.name}
              subtitle={`${g.meals_needed} meals`} />
          ))}
        </Card>
      ) : null}
      <SubstituteCard shiftId={s.primary_shift_id ?? s.id}
        offerId={myOffer?.id} replacement={s.replacement}
        canManage={canManage} onDetail
        onChanged={() => { void shift.reload();
          void offers.reload(); }} />
      {myOffer ? (
        <Card>
          <Text style={typography.heading}>
            {s.replacement ? 'Ask more families'
              : "Can't make it?"}
          </Text>
          <Text style={typography.small}>
            Pick contributors on this Signup, or search friends, to
            take over your role. Accepting assigns them. You keep
            the role until someone accepts.
          </Text>
          {contributorFamilies.map((c) => (
            <Chip key={String(c.family_id)}
              selected={picked.includes(String(c.family_id))}
              label={`${picked.includes(String(c.family_id)) ? '✓ ' : ''}${c.family_name ?? c.name} · contributor`}
              onPress={() => toggle(String(c.family_id))} />
          ))}
          <TextField label="Search friends by family name" value={friendQ}
            onChangeText={setFriendQ} placeholder="e.g. Sharma" />
          <TextLink title="Search" onPress={() => {
            void api.searchFamilies(friendQ).then(setFriends).catch(() => setFriends([]));
          }} />
          {friends.map((f) => (
            <Chip key={String(f.id)} selected={picked.includes(String(f.id))}
              label={`${picked.includes(String(f.id)) ? '✓ ' : ''}${f.name}`}
              onPress={() => toggle(String(f.id))} />
          ))}
          {notice ? <Notice message={notice} tone="success" /> : null}
          <Button title={picked.length
            ? `Ask ${picked.length} selected to take over`
            : 'Find a substitute'}
            onPress={() => {
              void api.requestReplacement(myOffer.id, undefined, picked)
                .then(() => { setNotice(picked.length
                  ? 'Asked. First to accept is assigned your role.'
                  : 'We are looking for a substitute.');
                  void shift.reload(); void offers.reload(); })
                .catch(() => setNotice('That did not go through.'));
            }} />
        </Card>
      ) : null}
      {(canManage || (s.cook_family && user?.family_id
        && String(s.cook_family.id) === String(user.family_id))) ? (
        <TeamInviteCard s={s}
          onChanged={() => void shift.reload()} />
      ) : null}
      {canManage ? (
        <Button title="Invite / assign families"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: s.primary_shift_id ?? s.id })} />
      ) : null}
      {canManage && (s.invite_history ?? s.invites) ? (
        <InviteHistory rows={s.invite_history ?? s.invites ?? []} />
      ) : null}
      <SignupAttendanceCard shiftId={s.primary_shift_id ?? s.id} />
    </Screen>
  );
}

export function SignupDeliveryScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const shift = useShift(route.params.shiftId);
  const s = shift.data;
  if (shift.loading && !s) return <Screen><Loading /></Screen>;
  if (!s) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={() => void shift.reload()} /></Screen>;
  }
  const details = s.delivery_details;
  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Text style={typography.title}>Delivery</Text>
      <Header s={s} />
      <Card>
        <Text style={typography.heading}>Pickup</Text>
        <Text style={typography.body}>
          {details?.pickup.address
            ?? details?.pickup.label
            ?? (s.cook_family
              ? `From ${displayName(s.cook_family.name, 'host family')}`
              : 'Pickup is set once a host family signs up.')}
          {details?.pickup.time
            ? ` · ${formatTime(details.pickup.time)}` : ''}
        </Text>
        {details?.pickup.host_family_id || s.cook_family ? (
          <FamilyLink
            familyId={details?.pickup.host_family_id
              ?? s.cook_family?.id}
            name={details?.pickup.host_family
              ?? s.cook_family?.name}
            avatarUrl={s.cook_family?.avatar_url} size={36}
            subtitle="Host family" />
        ) : null}
        {details?.pickup.host_contact ? (
          <Text style={typography.small}>
            {details.pickup.host_contact.name} ·{' '}
            {details.pickup.host_contact.phone}
          </Text>
        ) : null}
      </Card>
      <Card>
        <Text style={typography.heading}>Drop-offs</Text>
        {(details?.dropoffs ?? [{
          shelter_id: String(s.shelter?.id ?? ''),
          name: s.shelter?.name ?? 'Shelter',
          address: s.shelter?.address, notes: s.shelter?.notes,
          meals_needed: s.meals_needed ?? 0,
        }]).map((drop) => (
          <View key={drop.shelter_id || drop.name} style={{ gap: 2 }}>
            <ShelterLink shelterId={drop.shelter_id || undefined}
              name={drop.name}
              subtitle={`${drop.meals_needed} meals`} />
            {drop.address ? (
              <Text style={typography.small}>{drop.address}</Text>
            ) : null}
            {drop.contact_name || drop.contact_phone ? (
              <Text style={typography.small}>
                {[drop.contact_name, drop.contact_phone]
                  .filter(Boolean).join(' · ')}
              </Text>
            ) : null}
            {drop.notes ? (
              <Text style={typography.small}>{drop.notes}</Text>
            ) : null}
          </View>
        ))}
      </Card>
      <Text style={typography.small}>
        Shelter contact details are shown to the Signup team and
        organizers only.
      </Text>
    </Screen>
  );
}

export function SignupContributionsScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const { user } = useAuth();
  const shift = useShift(route.params.shiftId);
  const s = shift.data;
  const family = useAsync(
    () => api.myFamily().catch(() => undefined), []);
  const isHost = Boolean(s?.cook_family && user?.family_id
    && String(s.cook_family.id) === String(user.family_id));
  const [zelle, setZelle] = useState<string | undefined>();
  const [venmo, setVenmo] = useState<string | undefined>();
  const [paypal, setPaypal] = useState<string | undefined>();
  const [display, setDisplay] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  if (shift.loading && !s) return <Screen><Loading /></Screen>;
  if (!s) {
    return <Screen><ErrorState
      message={shift.error ?? 'Signup not found.'}
      onRetry={() => void shift.reload()} /></Screen>;
  }
  const handles = s.payment_handles;
  const lines = handles ? [
    handles.zelle ? `Zelle: ${handles.zelle}` : null,
    handles.venmo ? `Venmo: ${handles.venmo}` : null,
    handles.paypal ? `PayPal: ${handles.paypal}` : null,
  ].filter(Boolean) as string[] : [];

  const save = async () => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.updateMyFamily({
        zelle_handle: (zelle ?? family.data?.zelle_handle ?? '').trim(),
        venmo_handle: (venmo ?? family.data?.venmo_handle ?? '').trim(),
        paypal_handle: (paypal ?? family.data?.paypal_handle ?? '').trim(),
        payment_display_name:
          (display ?? family.data?.payment_display_name ?? '').trim(),
      });
      setNotice('Payment details saved. Your Signup team can now '
        + 'contribute for supplies.');
      await Promise.all([shift.reload(), family.reload()]);
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Payment details could not be saved.');
    } finally { setBusy(false); }
  };

  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Text style={typography.title}>Contributions</Text>
      <Header s={s} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Card>
        <Text style={typography.heading}>
          {handles
            ? `Pay ${handles.host_family} for supplies`
            : 'Contribute for supplies'}
        </Text>
        {lines.length ? lines.map((line) => (
          <Text key={line} selectable style={typography.body}>{line}</Text>
        )) : (
          <Text style={typography.small}>
            {s.contribute_cta?.message
              ?? (isHost
                ? 'Add Zelle, Venmo or PayPal below so your team can '
                  + 'contribute for supplies.'
                : 'No payment details yet. The host can add them here.')}
          </Text>
        )}
        {handles?.display_name ? (
          <Text style={typography.small}>
            Name shown: {handles.display_name}
          </Text>
        ) : null}
        {lines.length ? (
          <TextLink title="Copy payment details"
            onPress={() => void Share.share({
              message: lines.join('\n'),
            })} />
        ) : null}
        <Text style={typography.small}>
          Payment details are visible to this Signup team and
          organizers only — never in the Sewa Feed, share cards,
          or WhatsApp messages.
        </Text>
      </Card>
      {isHost ? (
        <Card>
          <Text style={typography.heading}>Family-default payment details</Text>
          <Text style={typography.small}>
            Family default: saved on your family profile and shown on all your Signups. For different details on this Signup only, use Cooking on the Signup page.
          </Text>
          <TextField label="Zelle (optional)"
            value={zelle ?? family.data?.zelle_handle ?? ''}
            onChangeText={setZelle} autoCapitalize="none" />
          <TextField label="Venmo (optional)"
            value={venmo ?? family.data?.venmo_handle ?? ''}
            onChangeText={setVenmo} autoCapitalize="none" />
          <TextField label="PayPal (optional)"
            value={paypal ?? family.data?.paypal_handle ?? ''}
            onChangeText={setPaypal} autoCapitalize="none" />
          <TextField label="Name shown (optional)"
            value={display ?? family.data?.payment_display_name ?? ''}
            onChangeText={setDisplay} />
          <Button title="Save payment details" loading={busy}
            onPress={() => void save()} />
        </Card>
      ) : null}
    </Screen>
  );
}
