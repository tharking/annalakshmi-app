import React, { useEffect, useRef, useState } from 'react';
import { SignupAttendanceCard } from './VolunteerHoursScreen';
import { Image, Pressable, Share, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { Id, Shift } from '../api/types';
import {
  Button, Card, Chip, confirmAction, ErrorState, ListRow, Loading, Notice,
  RoleTiles, Screen, TextField, TextLink,
} from '../components/ui';
import { FamilyAvatar } from '../components/ProfilePicture';
import { FamilyLink, ShelterLink } from '../components/EntityLinks';
import { InviteHistory } from '../components/InviteHistory';
import { ActionItemsList } from '../components/ActionItems';
import { SubstituteCard } from '../components/SubstituteCard';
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
  const { isOrganizer, organizerShelterIds, user } = useAuth();
  const { shiftId, section } = route.params;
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
    } else if (target === 'delivery') {
      navigation.navigate('SignupDelivery', { shiftId: id });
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
    if (!s || !section || section === 'overview'
      || section === 'substitute') return;
    if (s.primary_shift_id
      && String(s.primary_shift_id) !== String(shiftId)) return;
    const key = `${shiftId}:${section}`;
    if (openedSection.current === key) return;
    openedSection.current = key;
    openSection(section, s);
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

  const supplies = s.supplies_checklist ?? [];
  const claimed = supplies.filter(
    (line) => (line.claims ?? []).some(
      (c) => c.status === 'claimed' || c.status === 'brought')).length;
  const handles = s.payment_handles;
  const handleKinds = handles ? [
    handles.zelle ? 'Zelle' : null,
    handles.venmo ? 'Venmo' : null,
    handles.paypal ? 'PayPal' : null,
  ].filter(Boolean).join(' / ') : '';
  const peopleCount = s.contributor_count
    ?? s.contributors?.length ?? 0;

  // One next action, by lifecycle and role.
  let next: { title: string; section: SignupSection } | null = null;
  if (!isPast && stage === 'unassigned') {
    next = canManage
      ? { title: 'Assign a family', section: 'invites' }
      : { title: 'Sign up / invite', section: 'invites' };
  } else if (!isPast && stage === 'confirmed'
    && (isHost || canManage) && !s.menu_names?.length
    && s.menu_mode !== 'outside_app') {
    next = { title: 'Choose the menu', section: 'menu' };
  } else if ((stage === 'waiting_for_pics'
      || stage === 'confirmed')
      && s.cook_family && (isHost || canManage)
      && String(s.date) <= localTodayISO()) {
    next = { title: 'Complete Signup', section: 'photos' };
  } else if (stage === 'waiting_for_pics') {
    next = { title: 'Add pics / confirm details', section: 'photos' };
  } else if (stage === 'ready_for_post' && canManage) {
    next = { title: 'Review thank-you post', section: 'post' };
  } else if (!isPast && stage === 'confirmed'
    && (isHost || canManage)) {
    next = { title: 'Invite others', section: 'invites' };
  }

  return (
    <Screen onRefresh={() => void shift.reload()}
      refreshing={shift.refreshing}>
      <Header s={s} canManage={canManage} />
      {(s.action_items?.length ?? 0) > 0
        && !s.viewer_cancelled_invite ? (
        <Card>
          <ActionItemsList items={s.action_items}
            shiftId={s.primary_shift_id ?? s.id} max={6} />
        </Card>
      ) : null}
      {s.completion_source === 'app' ? (
        <Notice message={`Auto-completed by the app because 8 days passed. The host did not confirm this Signup.${s.thank_you_no_pics ? ' No pics — the thank-you post uses family names and shelter.' : ''}`} />
      ) : null}
      {s.cancellation_source === 'app' ? (
        <Notice message="Auto-cancelled by the app. No family signed up, so this Signup did not happen." />
      ) : null}
      {s.viewer_cancelled_invite ? (
        <Notice tone="error" message={s.viewer_cancelled_invite.message} />
      ) : null}
      {!isPast && stage === 'confirmed'
        && (isHost || canManage || (s.addable_shelters?.length ?? 0) > 0) ? (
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
              {(s.linked_shifts?.length ?? 0) > 0
                && (isHost || canManage) ? (
                <Pressable accessibilityRole="button"
                  accessibilityLabel={`Unlink ${g.name}`}
                  onPress={() => { void (async () => {
                    if (await confirmAction(`Unlink ${g.name}?`,
                      `Remove ${g.name} (${g.meals_needed} meals)? `
                      + 'It becomes its own Signup needing a family. '
                      + 'Organizers will be notified and '
                      + 'volunteer invitations will start for it.',
                      `Unlink ${g.name}`)) {
                      await api.unlinkLinkedShift(g.shift_id);
                      await shift.reload();
                    }
                  })(); }}
                  style={{ paddingHorizontal: 10, paddingVertical: 4 }}>
                  <Text style={{ color: colors.danger,
                    fontFamily: fonts.semibold }}>×</Text>
                </Pressable>
              ) : null}
            </View>
          ))}
          {(s.addable_shelters ?? []).map((g) => (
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
        </Card>
      ) : null}
      {shareNote ? <Notice message={shareNote} /> : null}
      {!isPast ? (
        <SubstituteCard shiftId={s.primary_shift_id ?? s.id}
          offerId={(myOffers.data ?? []).find((o) =>
            String(o.primary_shift_id ?? o.shift?.id)
              === String(s.primary_shift_id ?? s.id)
            && o.status === 'accepted')?.id}
          replacement={s.replacement} canManage={canManage}
          onChanged={() => { void shift.reload();
            void myOffers.reload(); }} />
      ) : null}
      {next && !s.viewer_cancelled_invite ? (
        <Button title={next.title}
          onPress={() => next!.title === 'Complete Signup'
            ? navigation.navigate('CompleteSignup',
              { shiftId: s.primary_shift_id ?? s.id })
            : openSection(next!.section, s)} />
      ) : null}
      {canManage && s.past_unfilled ? (
        <Card>
          <Text style={typography.heading}>
            {s.past_unfilled.label}
          </Text>
          <Text style={typography.small}>
            {s.cook_family
              ? 'A host signed up, so the app auto-completes '
                + 'this after 8 days. Complete it now to review '
                + 'pics and volunteers.'
              : s.past_unfilled.recorded_service
              ? 'Service is recorded, so this will not auto-cancel. '
                + 'Please review and finish recording it.'
              : 'Record the service or assign the family who '
                + 'served before it auto-cancels.'}
          </Text>
          <Button title="Record service"
            onPress={() => openSection('photos', s)} />
          {!s.past_unfilled.recorded_service ? (
            <Button title="Assign" variant="secondary"
              onPress={() => openSection('invites', s)} />
          ) : null}
        </Card>
      ) : null}
      <ListRow icon="people" title="People & roles"
        subtitle={[
          s.cook_family
            ? `Host ${displayName(s.cook_family.name, 'host family')}`
            : isPast ? 'No host found' : 'Needs host',
          s.delivery_family
            ? `Delivery ${displayName(s.delivery_family.name, 'delivery family')}`
            : isPast ? 'No delivery found' : 'Needs delivery',
          peopleCount ? `${peopleCount} contributing` : null,
        ].filter(Boolean).join(' · ')}
        onPress={() => openSection('people', s)} />
      <ListRow icon="restaurant" title="Menu & supplies"
        subtitle={s.menu_names?.length
          ? `${s.menu_names.join(', ')}${supplies.length
            ? ` · supplies claimed ${claimed} of ${supplies.length}` : ''}`
          : s.menu_mode === 'outside_app'
            ? 'Handled outside the app'
            : 'Menu not chosen yet'}
        onPress={() => openSection('menu', s)} />
      <ListRow icon="heart" title="Contributions"
        subtitle={handleKinds
          ? `${handleKinds} open to the Signup team`
          : s.contribute_cta
            ? 'Join the team to contribute'
            : 'No payment details yet'}
        onPress={() => openSection('contributions', s)} />
      <ListRow icon="mail" title="Invites"
        subtitle={canManage
          ? 'Invite or assign families, share invitation link'
          : isHost
            ? 'Share the invitation link; joining as contributor is instant'
            : 'See who is on this Signup'}
        onPress={() => openSection('invites', s)} />
      <ListRow icon="car" title="Delivery"
        subtitle={s.delivery_family
          ? `${displayName(s.delivery_family.name, 'delivery family')} delivers`
          : isPast ? 'No delivery found' : 'Needs delivery'}
        onPress={() => openSection('delivery', s)} />
      <ListRow icon="camera" title="Photos"
        subtitle={(s.consented_photo_count ?? s.photo_count)
          ? `${s.consented_photo_count ?? s.photo_count} pics shared`
          : 'No pics yet'}
        onPress={() => openSection('photos', s)} />
      {canManage ? (
        <ListRow icon="megaphone" title="Thank-you post"
          subtitle={stage === 'ready_for_post'
            ? 'Ready to post — select pics, edit message'
            : stage === 'waiting_for_pics'
              ? 'Waiting for pics / details — prepare the draft'
              : stage === 'completed'
                ? 'Posted — view the final post' : 'After service'}
          onPress={() => openSection('post', s)} />
      ) : null}
      {canManage && (s.invite_history ?? s.invites) ? (
        <InviteHistory rows={s.invite_history ?? s.invites ?? []} />
      ) : null}
      {s.photo_thumbnails?.length ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {s.photo_thumbnails.slice(0, 4).map((uri, i) => (
            <Image key={`${uri}-${i}`} source={{ uri }}
              style={{ width: 76, height: 76, borderRadius: 12 }}
              accessibilityLabel="Signup photo" />
          ))}
        </View>
      ) : null}
      <SignupAttendanceCard shiftId={s.primary_shift_id ?? s.id} />
    </Screen>
  );
}

export function SignupPeopleScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  const navigation = useNavigation<Nav>();
  const { isOrganizer, organizerShelterIds } = useAuth();
  const shift = useShift(route.params.shiftId);
  const offers = useAsync(() => api.myOffers().catch(() => []), []);
  const [picked, setPicked] = useState<string[]>([]);
  const [friendQ, setFriendQ] = useState('');
  const [friends, setFriends] = useState<{id: Id; name: string}[]>([]);
  const [notice, setNotice] = useState('');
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
        canManage={canManage}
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
      {canManage ? (
        <Button title="Invite / assign families"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: s.primary_shift_id ?? s.id })} />
      ) : null}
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
          <Text style={typography.heading}>Your payment details</Text>
          <Text style={typography.small}>
            Saved on your family profile and shown on your Signups.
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
