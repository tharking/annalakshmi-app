import { MemberAgeQuestion } from './MemberAgeQuestion';
import React, { useEffect, useRef, useState } from 'react';
import { HoursSummaryCard } from './VolunteerHoursScreen';
import { Image, Pressable, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  DetailPhoto, DetailSignupRow, FamilyDetail, FamilySearchResult,
  Id, ShelterDetail,
} from '../api/types';
import { FamilyLink, ShelterLink } from '../components/EntityLinks';
import { HistorySignupCard } from '../components/HistorySignupCard';
import { FindYourFamilyCard } from '../components/FamilyJoin';
import { InviteHistory } from '../components/InviteHistory';
import {
  AutoSchedulingStatusCard, explicitSchedulingMode,
  mappedShelterNamesOf,
} from '../components/guardrails';
import { NearbyShelterPicker } from '../components/NearbyShelterPicker';
import { FamilyAvatar } from '../components/ProfilePicture';
import {
  Button, Card, CheckboxRow, Chip, confirmAction, EmptyState,
  ErrorState, ListRow, Loading, Notice, Screen, StatTiles,
  TextField, TextLink, ToggleRow,
} from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import type {
  FamilySection, MainStackParamList, ShelterSection,
} from '../navigation/types';
import { typography } from '../theme';
import { displayName } from '../utils/displayName';
import {
  formatDate, formatTime, nextFreeSunday, signupDateError, signupDateHint,
} from '../utils/format';
import { relationshipLabel, statusLabel } from '../utils/labels';
import { nearbyMappingNote, parseCoordinates } from '../utils/nearbyShelters';
import { setDiagnosticsOptedOut } from '../utils/telemetry';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);
const plural = (n: number, one: string, many: string) =>
  (n === 1 ? one : many);

/**
 * One Family details landing + one Shelter details landing
 * (Kamal, Dec 28 2026), same pattern as Signup details: header,
 * stats, summary rows to subpages, deep-linkable to a section
 * (family/<id>?section=history, shelter/<id>?section=signups).
 * Visibility is server-gated in the payload; this screen only
 * renders what it was sent. Deleted concepts stay deleted:
 * contributor joining is instant (PR202/203).
 */

function useReloadOnFocus(reload: () => Promise<void>) {
  const first = useRef(true);
  useFocusEffect(React.useCallback(() => {
    if (first.current) { first.current = false; return; }
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []));
}

function PhotoStrip({ photos }: { photos: DetailPhoto[] }) {
  if (!photos.length) return null;
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {photos.slice(0, 12).map((photo) => (
        <Image key={photo.id} source={{ uri: photo.url }}
          style={{ width: 76, height: 76, borderRadius: 12 }}
          accessibilityLabel={photo.caption
            || 'Consented service photo'} />
      ))}
    </View>
  );
}

function SignupRowCard({ row, showFamilies = false }: {
  row: DetailSignupRow; showFamilies?: boolean;
}) {
  const subtitle = [
    row.role_label,
    row.needs?.length ? `Needs ${row.needs.join(' and ')}` : null,
    row.contributor_count
      ? `${row.contributor_count} ${plural(
        row.contributor_count, 'contributor', 'contributors')}`
      : null,
    row.status && row.status !== 'accepted'
      && row.status !== 'completed'
      ? statusLabel(row.status) : null,
  ].filter(Boolean).join(' · ') || undefined;
  return (
    <HistorySignupCard
      title={`${formatDate(row.date)}${
        row.start_time ? ` · ${formatTime(row.start_time)}` : ''}${
        row.meals_needed ? ` · ${row.meals_needed} meals` : ''}`}
      subtitle={subtitle}
      shiftId={row.shift_id}
      row={{
        lifecycleStage: row.lifecycle_stage,
        lifecycleLabel: row.lifecycle_label,
        completionLabel: row.completion_label,
        cancellationLabel: row.cancellation_label,
        thankYouNoPics: row.thank_you_no_pics,
        consentedPhotoCount: row.consented_photo_count,
        nextAction: row.next_action,
      }}>
      {row.shelter ? (
        <ShelterLink shelterId={row.shelter.id}
          name={row.shelter.name}
          subtitle={[row.shelter.city, row.shelter.area]
            .filter(Boolean).join(' · ') || undefined} />
      ) : null}
      {showFamilies && row.host_family ? (
        <FamilyLink familyId={row.host_family.id}
          name={row.host_family.name}
          avatarUrl={row.host_family.avatar_url}
          subtitle="Host" size={32} />
      ) : null}
      {showFamilies && row.delivery_family
        && row.delivery_family.id !== row.host_family?.id ? (
          <FamilyLink familyId={row.delivery_family.id}
            name={row.delivery_family.name}
            avatarUrl={row.delivery_family.avatar_url}
            subtitle="Delivery" size={32} />
        ) : null}
    </HistorySignupCard>
  );
}

/* ================= Family ================= */

function useFamilyDetail(familyId: Id, programSlug?: string) {
  const detail = useAsync(
    () => api.familyDetail(familyId, programSlug),
    [String(familyId), programSlug]);
  useReloadOnFocus(detail.reload);
  return detail;
}

const FAMILY_SECTION_TITLES: Record<FamilySection, string> = {
  overview: 'Family details', members: 'Family members',
  details: 'Family details', shelters: 'Shelters we serve',
  auto: 'Invite me to serve', history: 'Service history',
  invites: 'Invites', notifications: 'Notifications & privacy',
};

export function FamilyDetailScreen({ route }: {
  route: { params: { familyId: Id; section?: FamilySection;
    programSlug?: string } };
}) {
  const navigation = useNavigation<Nav>();
  const { familyId, section, programSlug } = route.params;
  const detail = useFamilyDetail(familyId, programSlug);
  const data = detail.data;
  const opened = useRef<string | undefined>(undefined);
  const [overflow, setOverflow] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  // Merge picker: search by name, never paste a family id.
  const [mergeQuery, setMergeQuery] = useState('');
  const [mergeResults, setMergeResults] =
    useState<FamilySearchResult[] | null>(null);
  const [mergePicked, setMergePicked] =
    useState<FamilySearchResult | null>(null);
  const [mergeSearching, setMergeSearching] = useState(false);
  const [attested, setAttested] = useState(false);
  const slug = data?.program?.slug ?? programSlug;

  // Deep link to a section: open that subpage on top of the
  // landing once, so back returns here.
  useEffect(() => {
    if (!data || !section || section === 'overview') return;
    if (section === 'notifications'
      && !data.notifications_privacy) return;
    if ((section === 'invites' || section === 'auto')
      && data.viewer === 'volunteer') return;
    const key = `${familyId}:${section}`;
    if (opened.current === key) return;
    opened.current = key;
    navigation.navigate('FamilySection', {
      familyId, section, programSlug: slug,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, section, familyId]);

  if (detail.loading && !data) {
    return <Screen><Loading label="Loading family…" /></Screen>;
  }
  if (!data) {
    return (
      <Screen>
        <ErrorState message={detail.error
          ?? 'This family could not be loaded.'}
          onRetry={() => void detail.reload()} />
      </Screen>
    );
  }
  const open = (target: FamilySection) => navigation.navigate(
    'FamilySection', { familyId, section: target, programSlug: slug });
  const adultNames = data.members.filter((m) => !m.is_minor)
    .map((m) => m.name);
  const joinedShelters = data.shelters.filter((s) => s.joined);
  const autoOn = explicitSchedulingMode(
    data.auto_scheduling ?? undefined) === 'auto';
  const roleLine = [
    data.viewer === 'self' ? 'Your family'
      : data.viewer === 'organizer' ? 'Organizer view'
        : 'Volunteer family',
    joinedShelters.length
      ? joinedShelters.map((s) => s.shelter.name).join(', ')
      : 'No shelter joined yet',
    data.since ? `Since ${formatDate(data.since)}` : null,
  ].filter(Boolean).join(' · ');

  const searchMergeDuplicate = async () => {
    if (mergeQuery.trim().length < 3) {
      setError('Type at least 3 letters of the family name.');
      return;
    }
    setMergeSearching(true); setError(undefined);
    setNotice(undefined); setMergePicked(null);
    try {
      // Existing privacy-safe search (name + adult first names,
      // never a phone). Exclude this family itself; the server
      // also excludes the organizer's own family.
      const results = await api.searchFamilies(mergeQuery.trim());
      setMergeResults(results.filter(
        (r) => String(r.id) !== String(familyId)));
    } catch (e) {
      setError(errText(e, 'Search did not go through. '
        + 'Please try again.'));
    } finally { setMergeSearching(false); }
  };

  const overflowAction = async (
    action: 'merge' | 'remove' | 'delete') => {
    if (!slug) return;
    setError(undefined); setNotice(undefined);
    if (action === 'merge') {
      const absorbed = mergePicked?.id;
      if (!absorbed) {
        setError('Search and pick the duplicate family to merge '
          + 'into this family. Nothing was merged.');
        return;
      }
      const preview = await api.familyMerge(
        slug, familyId, absorbed, false).catch((e: unknown) => {
        setError(errText(e, 'Merge preview failed.'));
        return undefined;
      });
      if (!preview) return;
      const ok = await confirmAction('Merge duplicate family?',
        `${preview.absorbed?.family_name ?? 'The duplicate'} merges `
        + `into ${data.name}. Hours, Signups, members and history `
        + 'combine into this family and the duplicate record is '
        + 'removed. This cannot be undone.', 'Merge families');
      if (!ok) return;
      setBusy(true);
      try {
        await api.familyMerge(slug, familyId, absorbed, true);
        setNotice('Families merged. Hours and Signups are '
          + 'together now.');
        setMergeQuery(''); setMergeResults(null);
        setMergePicked(null);
        await detail.reload();
      } catch (e) {
        setError(errText(e, 'Merge did not go through.'));
      } finally { setBusy(false); }
      return;
    }
    const hard = action === 'delete';
    const ok = await confirmAction(
      hard ? `Hard delete ${data.name}?` : `Remove ${data.name}?`,
      hard
        ? 'Only possible with no service history. The family '
          + 'record is deleted; logins are kept, unlinked.'
        : 'The family is removed from this program. History '
          + 'stays on record and they can be added back.',
      hard ? 'Hard delete' : 'Remove family');
    if (!ok) return;
    setBusy(true);
    try {
      await api.removeProgramMember(slug, familyId, hard);
      setNotice(hard ? 'Family deleted.' : 'Family removed.');
      navigation.goBack();
    } catch (e) {
      setError(errText(e, 'That did not go through.'));
    } finally { setBusy(false); }
  };

  const toggleTestFlag = async (value: boolean) => {
    if (!slug) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.updateProgramMember(slug, data.family_id,
        { is_demo: value });
      setNotice(value
        ? 'Marked as a test family. Hidden unless debug is on.'
        : 'No longer a test family. Visible to everyone.');
      await detail.reload();
    } catch (e) {
      setError(errText(e, 'Test family flag was not changed.'));
    } finally { setBusy(false); }
  };

  const toggleInvitations = async () => {
    if (!slug) return;
    if (!autoOn && !attested) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.recordWhatsAppOptIn(
        slug, data.family_id, autoOn ? 'manual_only' : 'auto',
        autoOn ? 'Organizer turned off volunteer invitations from '
          + 'Family details'
          : 'Organizer attested this family agreed to volunteer '
            + 'invitations (Family details)');
      setNotice(autoOn ? 'Volunteer invitations are off.'
        : 'Volunteer invitations are on.');
      setAttested(false);
      await detail.reload();
    } catch (e) {
      setError(errText(e, 'Volunteer invitations were not changed.'));
    } finally { setBusy(false); }
  };

  return (
    <Screen onRefresh={() => void detail.reload()}
      refreshing={detail.refreshing}>
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center',
          gap: 14 }}>
          <FamilyAvatar name={data.name}
            avatarUrl={data.avatar_url} size={64} />
          <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
            <Text style={typography.title}>{data.name}</Text>
            <Text style={typography.small}>{roleLine}</Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap',
              gap: 8 }}>
              <Chip label={data.viewer === 'self' ? 'Your family'
                : data.viewer === 'organizer' ? 'Organizer'
                  : 'Volunteer'} />
              {data.is_test_family ? <Chip label="Test family" /> : null}
              {data.membership_status
                && data.membership_status !== 'active' ? (
                  <Chip label={statusLabel(data.membership_status)} />
                ) : null}
            </View>
          </View>
          {data.permissions.can_merge_remove_delete ? (
            <TextLink title={overflow ? 'Close' : 'More'}
              onPress={() => setOverflow(!overflow)} />
          ) : null}
        </View>
        <StatTiles tiles={[
          { label: 'Signups served', value: String(data.stats.signups) },
          { label: 'Meals credited',
            value: String(data.stats.meals_credited) },
          { label: 'Upcoming', value: String(data.stats.upcoming) },
        ]} />
      </Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {data.viewer === 'self' ? (
        data.members.filter((m) => !m.is_minor
          && (m.has_login || m.phone?.trim())).length > 1 ? (
          <Card>
            <Text style={typography.heading}>Duplicate family?</Text>
            <Text style={typography.body}>
              Your family already has another adult with a number,
              so it cannot be combined by one person asking. Ask an
              organizer for help merging a duplicate family.
            </Text>
          </Card>
        ) : (
          <FindYourFamilyCard variant="duplicate"
            onJoined={() => void detail.reload()} />
        )
      ) : null}
      {data.viewer === 'organizer'
        && (data.permissions.can_edit_auto
          || data.permissions.can_flip_test_flag
          || data.permissions.can_merge_remove_delete) ? (
          <Card>
            <Text style={typography.heading}>Organizer actions</Text>
            <Text style={typography.body}>
              Volunteer invitations are {autoOn ? 'on' : 'off'}.
              {data.stats.upcoming === 0
                && !(data.invites?.pending_count ?? 0)
                ? ' No Signup or invite yet.' : ''}
              {joinedShelters.length === 0 && !autoOn
                ? ' No shelter mapped yet.' : ''}
            </Text>
            {!autoOn && data.permissions.can_edit_auto ? (<>
              <Text style={typography.small}>
                Invitation only. Nothing is assigned until they
                accept. Only a few families are invited at a time
                to avoid spam, and each family is reminded before
                the next family is invited.
              </Text>
              <CheckboxRow
                label="This family agreed to volunteer invitations"
                value={attested} onChange={setAttested} />
            </>) : null}
            {data.permissions.can_edit_auto ? (
              <Button title={autoOn ? 'Turn off invitations'
                  : 'Turn on invitations'} loading={busy}
                disabled={!autoOn && (!attested
                  || joinedShelters.length === 0)}
                onPress={() => void toggleInvitations()} />
            ) : null}
            {data.permissions.can_flip_test_flag ? (
              <ToggleRow label="Test family"
                description={data.is_test_family
                  ? 'Hidden from volunteers unless Profile debug is on.'
                  : 'Mark only for testing accounts, not real volunteers.'}
                value={Boolean(data.is_test_family)} disabled={busy}
                onChange={(v) => void toggleTestFlag(v)} />
            ) : null}
            {data.permissions.can_merge_remove_delete ? (
              <Button title="Remove family from program"
                variant="danger" loading={busy}
                onPress={() => void overflowAction('remove')} />
            ) : null}
          </Card>
        ) : null}
      {overflow && data.permissions.can_merge_remove_delete ? (
        <Card>
          <Text style={typography.heading}>More organizer actions</Text>
          <Text style={typography.small}>
            Organizer access itself changes only in Manage, Setup,
            Program settings. It is never changed from a family page.
          </Text>
          <Text style={typography.bodyStrong}>
            Merge a duplicate into {data.name}
          </Text>
          <Text style={typography.small}>
            Search by family name, or an adult member's first name,
            and pick the duplicate record. Preview first; nothing
            changes until you confirm.
          </Text>
          <TextField label="Search duplicate family"
            value={mergeQuery} onChangeText={setMergeQuery}
            placeholder="e.g. Sharma"
            hint="Family name, or an adult member's first name." />
          <Button title="Search" variant="secondary"
            loading={mergeSearching} disabled={busy}
            onPress={() => void searchMergeDuplicate()} />
          {mergeResults !== null && mergeResults.length === 0 ? (
            <Notice message={'No family found with that name. '
              + 'Check the spelling. Name-only families with no '
              + 'adult number do not appear here; merge those '
              + 'from Volunteers.'} />
          ) : null}
          {(mergeResults ?? []).map((family) => (
            <CheckboxRow key={String(family.id)}
              label={family.name}
              description={family.adult_first_names.length
                ? `Adults: ${family.adult_first_names.join(', ')}`
                : undefined}
              value={mergePicked?.id === family.id}
              disabled={busy}
              onChange={() => setMergePicked(
                mergePicked?.id === family.id ? null : family)} />
          ))}
          <Button title={mergePicked
            ? `Preview merge of ${mergePicked.name}`
            : 'Pick the duplicate above'}
            variant="secondary" loading={busy}
            disabled={!mergePicked}
            onPress={() => void overflowAction('merge')} />
          <Button title="Hard delete (no history only)"
            variant="ghost" loading={busy}
            onPress={() => void overflowAction('delete')} />
        </Card>
      ) : null}
      <ListRow icon="people" title="Family members"
        subtitle={adultNames.length
          ? adultNames.join(', ')
          : 'No adult names shown'}
        onPress={() => open('members')} />
      {data.details ? (
        <ListRow icon="home" title="Family details"
          subtitle={[
            data.details.home_address ? 'Home address saved' : null,
            [data.details.zelle_handle ? 'Zelle' : null,
              data.details.venmo_handle ? 'Venmo' : null,
              data.details.paypal_handle ? 'PayPal' : null,
            ].filter(Boolean).join(' / ') || null,
          ].filter(Boolean).join(' · ') || 'Name, address, payment'}
          onPress={() => open('details')} />
      ) : null}
      <ListRow icon="location" title="Shelters we serve"
        subtitle={joinedShelters.length
          ? joinedShelters.map((s) => s.shelter.name).join(', ')
          : 'Not mapped to a shelter yet'}
        onPress={() => open('shelters')} />
      {data.auto_scheduling !== undefined
        && data.viewer !== 'volunteer' ? (
          <ListRow icon="repeat" title="Invite me to serve"
            subtitle={`${autoOn ? 'On' : 'Off'}${
              data.auto_scheduling?.pending_invites
                ? ` · ${data.auto_scheduling.pending_invites} ${
                  plural(data.auto_scheduling.pending_invites,
                    'invite', 'invites')} waiting` : ''}`}
            onPress={() => open('auto')} />
        ) : null}
      <ListRow icon="calendar" title="Service history"
        subtitle={`${data.stats.signups} ${
          plural(data.stats.signups, 'Signup', 'Signups')} served · ${
          data.stats.meals_credited} meals credited`}
        onPress={() => open('history')} />
      {data.invites ? (
        <ListRow icon="mail" title="Invites"
          subtitle={data.invites.pending_count
            ? `${data.invites.pending_count} pending`
            : 'No pending invites'}
          badgeCount={data.invites.pending_count}
          onPress={() => open('invites')} />
      ) : null}
      {data.notifications_privacy ? (
        <ListRow icon="notifications"
          title="Notifications & privacy"
          subtitle="Push, WhatsApp, hide number, do not tag"
          onPress={() => open('notifications')} />
      ) : null}
      <PhotoStrip photos={data.history.photos} />
    </Screen>
  );
}

function FamilyMembersSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const slug = data.program?.slug;
  const canEdit = data.permissions.can_edit_members;
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [minor, setMinor] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {data.members.length === 0 ? (
        <EmptyState title="No members shown"
          message="Adult names appear here when the family shares them." />
      ) : data.members.map((member, i) => (
        <Card key={member.id ?? `${member.name}-${i}`}>
          <View style={{ flexDirection: 'row', alignItems: 'center',
            gap: 10 }}>
            <FamilyAvatar name={member.name}
              avatarUrl={member.is_minor ? null : member.avatar_url}
              size={40} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text style={typography.bodyStrong}>{member.name}</Text>
              <Text style={typography.small}>
                {[
                  member.is_primary ? 'Main contact' : null,
                  member.relationship
                    ? relationshipLabel(member.relationship) : null,
                  member.is_minor
                    ? 'Child under 18, kept private' : null,
                  member.phone ?? null,
                ].filter(Boolean).join(' · ')}
              </Text>
            </View>
          </View>
          {canEdit && member.id && !member.is_primary ? (
            <Button title={`Remove ${member.name}`} variant="danger"
              disabled={busy}
              onPress={async () => {
                const ok = await confirmAction(
                  `Remove ${member.name}?`,
                  'They will be removed from this family. Past '
                  + 'Signups stay in history.', 'Remove');
                if (!ok) return;
                void act(async () => {
                  if (data.viewer === 'self') {
                    await api.removeMember(member.id!);
                  } else if (slug) {
                    await api.removeProgramFamilyMember(
                      slug, data.family_id, member.id!);
                  }
                  return `${member.name} removed.`;
                });
              }} />
          ) : null}
        </Card>
      ))}
      {canEdit ? (
        <Card>
          <Text style={typography.heading}>Add a family member</Text>
          <TextField label="Name" value={name} onChangeText={setName} />
          <MemberAgeQuestion value={minor}
            onChange={(v) => { setMinor(v); if (v) setPhone(''); }} />
          {minor === false ? (
            <TextField label="Mobile number (optional)"
              value={phone} onChangeText={setPhone}
              keyboardType="phone-pad" />
          ) : null}
          <Button title="Add member" loading={busy}
            onPress={() => void act(async () => {
              if (!name.trim()) throw new Error('Enter their name.');
              if (minor == null) throw new Error('Choose Yes or No for Child under 18.');
              const body = {
                name: name.trim(), relationship: 'other',
                phone: minor ? '' : phone.trim(),
                is_minor_override: minor,
              };
              if (data.viewer === 'self') {
                await api.addMember(body);
              } else if (slug) {
                await api.addProgramFamilyMember(
                  slug, data.family_id, body);
              }
              setName(''); setPhone(''); setMinor(null);
              return 'Member added.';
            })} />
        </Card>
      ) : (
        <Text style={typography.small}>
          Read-only. Only this family and organizers can change
          family members. Children are never listed here.
        </Text>
      )}
    </>
  );
}

function FamilyDetailsSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const details = data.details;
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  if (!details) {
    return <EmptyState title="Private details"
      message="Address and payment details are shown only to this family and organizers." />;
  }
  const value = (key: keyof typeof details) =>
    form[key] ?? details[key] ?? '';
  const set = (key: string, v: string) =>
    setForm((f) => ({ ...f, [key]: v }));
  const canEdit = data.permissions.can_edit_details;
  return (
    <Card>
      <Text style={typography.small}>
        Home address is shared only with a Signup team and
        organizers. Payment details are shown only to the Signup
        team and organizers, never publicly or on WhatsApp.
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <TextField label="Family name" value={value('name')}
        editable={canEdit} onChangeText={(v) => set('name', v)} />
      <TextField label="Home address" value={value('home_address')}
        editable={canEdit}
        onChangeText={(v) => set('home_address', v)} />
      <TextField label="Home ZIP code" value={value('home_zip')}
        editable={canEdit} keyboardType="number-pad" maxLength={5}
        onChangeText={(v) => set('home_zip',
          v.replace(/[^0-9]/g, '').slice(0, 5))} />
      <TextField label="Zelle (optional)" value={value('zelle_handle')}
        editable={canEdit} autoCapitalize="none"
        onChangeText={(v) => set('zelle_handle', v)} />
      <TextField label="Venmo (optional)" value={value('venmo_handle')}
        editable={canEdit} autoCapitalize="none"
        onChangeText={(v) => set('venmo_handle', v)} />
      <TextField label="PayPal (optional)"
        value={value('paypal_handle')} editable={canEdit}
        autoCapitalize="none"
        onChangeText={(v) => set('paypal_handle', v)} />
      <TextField label="Name on payment account (optional)"
        value={value('payment_display_name')} editable={canEdit}
        onChangeText={(v) => set('payment_display_name', v)} />
      {canEdit ? (
        <Button title="Save family details" loading={busy}
          onPress={async () => {
            setBusy(true); setError(undefined); setNotice(undefined);
            try {
              await api.updateFamilyDetail(data.family_id, {
                name: value('name').trim(),
                home_address: value('home_address').trim(),
                home_zip: value('home_zip').trim(),
                zelle_handle: value('zelle_handle').trim(),
                venmo_handle: value('venmo_handle').trim(),
                paypal_handle: value('paypal_handle').trim(),
                payment_display_name:
                  value('payment_display_name').trim(),
                program_slug: data.program?.slug,
              });
              setForm({});
              setNotice('Family details saved.');
              await reload();
            } catch (e) {
              setError(errText(e, 'Details did not save.'));
            } finally { setBusy(false); }
          }} />
      ) : null}
    </Card>
  );
}

function FamilySheltersSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const slug = data.program?.slug;
  const shelters = useAsync(
    () => (slug && data.viewer !== 'volunteer'
      ? api.shelters(slug) : Promise.resolve([])), [slug]);
  const [pickedId, setPickedId] = useState<Id | undefined>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const joined = data.shelters.filter((s) => s.joined);
  const picked = (shelters.data ?? []).find(
    (s) => String(s.id) === String(pickedId));
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Text style={typography.body}>
        Selecting a nearby shelter also maps shelters within
        10 miles. Leaving one shelter sticks; the family stays
        mapped to its other shelters.
      </Text>
      {data.shelters.length === 0 ? (
        <EmptyState title="No shelters joined yet"
          message="Join a nearby shelter to get Signup invites there." />
      ) : data.shelters.map((row) => (
        <Card key={row.id}>
          <ShelterLink shelterId={row.shelter.id}
            name={row.shelter.name}
            subtitle={[
              [row.shelter.city, row.shelter.area]
                .filter(Boolean).join(' · '),
              row.joined ? 'Joined' : 'Left',
              row.eligible ? null : 'Not offered Signups here',
            ].filter(Boolean).join(' · ')} />
          {data.permissions.can_edit_shelters && row.joined ? (
            <Button title={`Leave ${row.shelter.name}`}
              variant="danger" disabled={busy}
              onPress={async () => {
                const ok = await confirmAction(
                  `Leave ${row.shelter.name}?`,
                  joined.length <= 1
                    ? 'This is the last joined shelter. Automatic '
                      + 'Signup offers stop until a nearby shelter '
                      + 'is selected again.'
                    : 'The family stays mapped to its other shelters.',
                  'Leave shelter');
                if (!ok) return;
                void act(async () => {
                  if (data.viewer === 'self') {
                    await api.leaveShelter(row.shelter.id);
                  } else {
                    await api.removeShelterVolunteer(
                      row.shelter.id, data.family_id);
                  }
                  return `Left ${row.shelter.name}.`;
                });
              }} />
          ) : null}
        </Card>
      ))}
      {data.permissions.can_edit_shelters
        && (shelters.data ?? []).length ? (
          <Card>
            <Text style={typography.heading}>
              Join a nearby shelter
            </Text>
            <NearbyShelterPicker shelters={shelters.data ?? []}
              selectedId={pickedId}
              onSelect={(s) => setPickedId(s.id)} />
            <Button
              title={picked
                ? `Join ${picked.name} and nearby shelters`
                : 'Join nearby shelters'}
              disabled={!picked} loading={busy}
              onPress={async () => {
                if (!picked) return;
                const ok = await confirmAction(
                  `Join ${picked.name}?`,
                  nearbyMappingNote(picked, shelters.data ?? []),
                  'Join shelter');
                if (!ok) return;
                void act(async () => {
                  if (data.viewer === 'self') {
                    await api.joinShelter(picked.id);
                  } else {
                    await api.addShelterVolunteer(picked.id, {
                      family_id: data.family_id,
                    });
                  }
                  return `Mapped to ${picked.name} and nearby shelters.`;
                });
              }} />
            {data.viewer === 'self' ? (
              <TextLink title="My shelters and home ZIP"
                onPress={() => navigation.navigate('MyShelters')} />
            ) : null}
          </Card>
        ) : null}
    </>
  );
}

function FamilyAutoSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const slug = data.program?.slug;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [attested, setAttested] = useState(false);
  if (data.viewer === 'volunteer' || !data.auto_scheduling) {
    return <EmptyState title="Private setting"
      message="Volunteer invitations are shown only to this family and organizers." />;
  }
  const on = explicitSchedulingMode(data.auto_scheduling) === 'auto';
  const mapped = mappedShelterNamesOf(
    { mapped_shelter_names: data.shelters.filter((s) => s.joined)
      .map((s) => s.shelter.name) }, data.auto_scheduling);
  if (data.viewer === 'self') {
    return (
      <AutoSchedulingStatusCard info={data.auto_scheduling}
        mappedShelterNames={mapped} joinedShelterNames={mapped}
        programSlug={slug} onChanged={reload} />
    );
  }
  const toggle = async (turnOn: boolean) => {
    if (!slug) return;
    if (turnOn && !attested) return;
    if (!turnOn) {
      const ok = await confirmAction(
        'Turn off invitations?',
        'No Signups will be offered automatically. The family '
          + 'can still pick Signups itself.',
        'Turn off');
      if (!ok) return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      await api.recordWhatsAppOptIn(
        slug, data.family_id, turnOn ? 'auto' : 'manual_only',
        turnOn ? 'Organizer attested this family agreed to '
          + 'volunteer invitations (Family details)'
          : 'Organizer turned off volunteer invitations from '
            + 'Family details');
      setNotice(turnOn ? 'Volunteer invitations are on.'
        : 'Volunteer invitations are off.');
      await reload();
    } catch (e) {
      setError(errText(e, 'Volunteer invitations were not changed.'));
    } finally { setBusy(false); }
  };
  return (
    <Card>
      <Text style={typography.heading}>
        Volunteer invitations are {on ? 'on' : 'off'}
      </Text>
      <Text style={typography.body}>
        {mapped.length
          ? `Mapped shelters: ${mapped.join(', ')}.`
          : 'No shelter joined yet. Join a nearby shelter first.'}
        {data.auto_scheduling.pending_invites
          ? ` ${data.auto_scheduling.pending_invites} ${
            plural(data.auto_scheduling.pending_invites,
              'invite', 'invites')} waiting.` : ''}
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {!on && data.permissions.can_edit_auto ? (<>
        <Text style={typography.small}>
          Invitation only. Nothing is assigned until they accept.
          Only a few families are invited at a time to avoid spam,
          and each family is reminded before the next family is
          invited. They can decline or ask for another date.
        </Text>
        <CheckboxRow
          label="This family agreed to volunteer invitations"
          value={attested} onChange={setAttested} />
      </>) : null}
      {data.permissions.can_edit_auto ? (
        <Button title={on ? 'Turn off invitations'
          : 'Turn on invitations'} loading={busy}
          disabled={!on && (mapped.length === 0 || !attested)}
          onPress={() => void toggle(!on)} />
      ) : null}
    </Card>
  );
}

function FamilyHistorySection({ data }: { data: FamilyDetail }) {
  return (
    <>
      <Card>
        <StatTiles tiles={[
          { label: 'Signups served',
            value: String(data.stats.signups) },
          { label: 'Meals credited',
            value: String(data.stats.meals_credited) },
          { label: 'Upcoming', value: String(data.stats.upcoming) },
        ]} />
        <Text style={typography.small}>
          Tap a Signup to open its details. Photos shown are
          consented photos only.
        </Text>
      </Card>
      <Text style={typography.heading}>Upcoming</Text>
      {data.history.upcoming.length === 0
        ? <Text style={typography.small}>No upcoming Signups.</Text>
        : data.history.upcoming.map((row) => (
          <SignupRowCard key={row.offer_id ?? row.shift_id}
            row={row} />))}
      <Text style={typography.heading}>Past service</Text>
      {data.history.past.length === 0
        && data.history.service_records.length === 0
        ? <Text style={typography.small}>No past Signups yet.</Text>
        : null}
      {data.history.past.map((row) => (
        <SignupRowCard key={row.offer_id ?? row.shift_id} row={row} />
      ))}
      {data.history.service_records.map((record) => (
        <HistorySignupCard key={record.id}
          title={`${formatDate(record.date)} · ${
            record.meals_served} meals credited`}
          row={{ lifecycleLabel:
            `Imported past service · ${record.meals_served} meals credited` }}>
          {record.shelter ? (
            <ShelterLink shelterId={record.shelter.id}
              name={record.shelter.name} />
          ) : null}
        </HistorySignupCard>
      ))}
      <PhotoStrip photos={data.history.photos} />
    </>
  );
}

function FamilyInvitesSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  if (!data.invites) {
    return <EmptyState title="Private invites"
      message="Pending invites are shown only to this family and organizers." />;
  }
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  const pending = data.invites.signups.filter(
    (r) => r.status === 'offered');
  const past = data.invites.signups.filter(
    (r) => r.status !== 'offered');
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Text style={typography.heading}>Pending invites</Text>
      {pending.length === 0
        ? <Text style={typography.small}>No pending invites.</Text>
        : pending.map((row) => (
          <View key={row.offer_id ?? row.shift_id} style={{ gap: 8 }}>
            <SignupRowCard row={row} />
            {data.viewer === 'self' && row.offer_id ? (
              <View style={{ flexDirection: 'row', gap: 8 }}>
                <Button title="Accept invite" disabled={busy}
                  onPress={() => void act(async () => {
                    await api.acceptOffer(row.offer_id!);
                    return 'Invite accepted. See you there.';
                  })} />
                <Button title="Skip" variant="secondary"
                  disabled={busy}
                  onPress={() => void act(async () => {
                    await api.declineOffer(row.offer_id!);
                    return 'Skipped. Another family will be asked.';
                  })} />
              </View>
            ) : null}
            {data.viewer === 'organizer'
              && data.permissions.can_edit_invites ? (
                <Button title="Remind pending invites for this Signup"
                  variant="secondary" disabled={busy}
                  onPress={() => void act(async () => {
                    await api.remindPendingInvites(row.shift_id);
                    return 'Reminder sent to pending families '
                      + 'for this Signup.';
                  })} />
              ) : null}
          </View>
        ))}
      {data.invites.family_invites.length ? (
        <>
          <Text style={typography.heading}>Family invites</Text>
          {data.invites.family_invites.map((invite) => (
            <Card key={invite.id}>
              <Text style={typography.body}>
                {invite.invited_name || 'Family invite link'}
                {invite.expired ? ' · expired' : ' · waiting'}
              </Text>
              <Text style={typography.small}>
                Expires {formatDate(invite.expires_at.slice(0, 10))}
              </Text>
            </Card>
          ))}
        </>
      ) : null}
      {data.invites.history?.length ? (
        <InviteHistory rows={data.invites.history} showSignup />
      ) : past.length ? (
        <>
          <Text style={typography.heading}>Past invites</Text>
          {past.map((row) => (
            <SignupRowCard key={row.offer_id ?? row.shift_id}
              row={row} />
          ))}
        </>
      ) : null}
    </>
  );
}

function FamilyNotificationsSection({ data, reload }: {
  data: FamilyDetail; reload: () => Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const prefs = data.notifications_privacy;
  const slug = data.program?.slug;
  const [consent, setConsent] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  useEffect(() => {
    if (prefs) setConsent({ ...prefs.consents });
  }, [prefs?.member_id]);
  if (!prefs) {
    return <EmptyState title="Your choices only"
      message="Notifications and privacy belong to each person. Organizers never see or change another adult's choices." />;
  }
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not save.')); }
    finally { setBusy(false); }
  };
  return (
    <Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <ToggleRow label="Push notifications"
        description="Signup offers, confirmations and reminders on this phone."
        value={prefs.push_enabled} disabled={busy}
        onChange={(v) => void act(async () => {
          await api.setNotificationPreferences(v);
          return v ? 'Push notifications are on.'
            : 'Push notifications are off.';
        })} />
      <ToggleRow label="WhatsApp messages"
        description="Signup offers, confirmations and reminders on WhatsApp. Sign-in codes still arrive."
        value={Boolean(prefs.whatsapp_enabled)} disabled={busy || !slug}
        onChange={(v) => {
          if (!slug) return;
          void act(async () => {
            const result = await api.setMyWhatsAppMessages(slug, v);
            return result.detail ?? (v
              ? 'WhatsApp messages are on.'
              : 'WhatsApp messages are off.');
          });
        }} />
      {([
        ['hide_phone', 'My phone: organizers only',
          'Off: your Signup team and family can see the number. Organizers can always see it to coordinate.'],
        ['hide_profile_picture', 'My picture: initials only',
          'Off: signed-in volunteers see your profile picture so they can choose who to cook with.'],
        ['no_tagging', 'Do not tag me in thank-you posts',
          'Off: tagging is allowed. Social usernames are never collected.'],
        ['diagnostics_off', 'Do not send app diagnostics',
          'On: no crash reports or usage totals are sent.'],
      ] as const).map(([key, label, description]) => (
        <ToggleRow key={key} label={label} description={description}
          value={Boolean(consent[key])}
          onChange={(v) => setConsent({ ...consent, [key]: v })} />
      ))}
      <Button title="Save privacy choices" loading={busy}
        disabled={!prefs.member_id}
        onPress={() => void act(async () => {
          await api.updateMemberConsents(prefs.member_id!, consent);
          setDiagnosticsOptedOut(Boolean(consent.diagnostics_off));
          return 'Privacy choices saved.';
        })} />
      <TextLink title="Notification settings"
        onPress={() => navigation.navigate('NotificationSettings')} />
      <TextLink title="Change phone number"
        onPress={() => navigation.navigate('PhoneChange')} />
    </Card>
  );
}

export function FamilySectionScreen({ route }: {
  route: { params: { familyId: Id; section: FamilySection;
    programSlug?: string } };
}) {
  const { familyId, section, programSlug } = route.params;
  const detail = useFamilyDetail(familyId, programSlug);
  const data = detail.data;
  if (detail.loading && !data) {
    return <Screen><Loading /></Screen>;
  }
  if (!data) {
    return (
      <Screen>
        <ErrorState message={detail.error ?? 'Family not found.'}
          onRetry={() => void detail.reload()} />
      </Screen>
    );
  }
  return (
    <Screen onRefresh={() => void detail.reload()}
      refreshing={detail.refreshing}>
      <Text style={typography.title}>
        {FAMILY_SECTION_TITLES[section]}
      </Text>
      <FamilyLink familyId={data.family_id} name={data.name}
        avatarUrl={data.avatar_url} size={40}
        subtitle={data.viewer === 'self' ? 'Your family'
          : data.viewer === 'organizer' ? 'Organizer view'
            : 'Volunteer family'} />
      {section === 'members' ? (
        <FamilyMembersSection data={data} reload={detail.reload} />
      ) : section === 'details' ? (
        <FamilyDetailsSection data={data} reload={detail.reload} />
      ) : section === 'shelters' ? (
        <FamilySheltersSection data={data} reload={detail.reload} />
      ) : section === 'auto' ? (
        <FamilyAutoSection data={data} reload={detail.reload} />
      ) : section === 'history' ? (
        <>
          {data.viewer === 'self' ? <HoursSummaryCard /> : null}
          <FamilyHistorySection data={data} />
        </>
      ) : section === 'invites' ? (
        <FamilyInvitesSection data={data} reload={detail.reload} />
      ) : section === 'notifications' ? (
        <FamilyNotificationsSection data={data}
          reload={detail.reload} />
      ) : (
        <FamilyHistorySection data={data} />
      )}
    </Screen>
  );
}

/* ================= Shelter ================= */

function useShelterDetail(shelterId: Id) {
  const detail = useAsync(
    () => api.shelterDetail(shelterId), [String(shelterId)]);
  useReloadOnFocus(detail.reload);
  return detail;
}

const SHELTER_SECTION_TITLES: Record<ShelterSection, string> = {
  overview: 'Shelter details', address: 'Address & notes',
  signups: 'Upcoming Signups', history: 'Past service & pics',
  rotation: 'Volunteers in rotation', menus: 'Shelter menus',
  edit: 'Edit shelter', closure: 'Shelter closure',
};

export function ShelterDetailScreen({ route }: {
  route: { params: { shelterId: Id; section?: ShelterSection;
    shelterName?: string } };
}) {
  const navigation = useNavigation<Nav>();
  const { shelterId, section } = route.params;
  const detail = useShelterDetail(shelterId);
  const data = detail.data;
  const opened = useRef<string | undefined>(undefined);
  const [overflow, setOverflow] = useState(false);
  useEffect(() => {
    if (!data || !section || section === 'overview') return;
    const key = `${shelterId}:${section}`;
    if (opened.current === key) return;
    opened.current = key;
    navigation.navigate('ShelterSection', {
      shelterId, section, shelterName: data.name,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, section, shelterId]);
  if (detail.loading && !data) {
    return <Screen><Loading label="Loading shelter…" /></Screen>;
  }
  if (!data) {
    return (
      <Screen>
        <ErrorState message={detail.error
          ?? 'This shelter could not be loaded.'}
          onRetry={() => void detail.reload()} />
      </Screen>
    );
  }
  const open = (target: ShelterSection) => navigation.navigate(
    'ShelterSection', { shelterId, section: target,
      shelterName: data.name });
  const needsCount = data.upcoming.filter(
    (r) => (r.needs ?? []).length).length;
  return (
    <Screen onRefresh={() => void detail.reload()}
      refreshing={detail.refreshing}>
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center',
          gap: 12 }}>
          <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
            <Text style={typography.title}>{data.name}</Text>
            <Text style={typography.small}>
              {[
                [data.city, data.area].filter(Boolean).join(' · '),
                data.meals_needed
                  ? `${data.meals_needed} meals` : null,
                data.next_service
                  ? `Next service ${formatDate(data.next_service.date)}`
                  : 'No upcoming service',
              ].filter(Boolean).join(' · ')}
            </Text>
            <View style={{ flexDirection: 'row', flexWrap: 'wrap',
              gap: 8 }}>
              <Chip label={data.status_label} />
              <Chip label={data.joined
                ? 'You serve here' : 'Not joined'} />
            </View>
          </View>
          <TextLink title={overflow ? 'Close' : 'More'}
            onPress={() => setOverflow(!overflow)} />
        </View>
        {(data.issues ?? []).map((issue) => (
          <Pressable key={issue.key} accessibilityRole="button"
            accessibilityLabel={`${issue.label}. Open details.`}
            onPress={() => {
              if (issue.shift_id) {
                navigation.navigate('SignupDetail', {
                  shiftId: issue.shift_id,
                  ...(issue.key === 'pics'
                    ? { section: 'photos' as const } : {}),
                });
              } else {
                open((issue.section as ShelterSection) ?? 'overview');
              }
            }}>
            <Text style={typography.body}>{issue.label}  ›</Text>
          </Pressable>
        ))}
      </Card>
      {overflow ? (
        <Card>
          <Text style={typography.heading}>Shelter actions</Text>
          {data.permissions.can_edit ? (
            <Button title="Edit shelter" variant="secondary"
              onPress={() => open('edit')} />
          ) : null}
          <Button
            title={data.is_active ? 'Close shelter' : 'Reopen shelter'}
            variant={data.is_active ? 'danger' : 'secondary'}
            onPress={() => open('closure')} />
          {data.permissions.can_manage_signups ? (
            <Button title="Add a Signup" variant="secondary"
              onPress={() => open('signups')} />
          ) : null}
        </Card>
      ) : null}
      <ListRow icon="location" title="Address & notes"
        subtitle={data.address || 'Address missing'}
        onPress={() => open('address')} />
      <ListRow icon="calendar" title="Upcoming Signups"
        subtitle={data.upcoming.length
          ? `${data.upcoming.length} upcoming${
            needsCount ? ` · ${needsCount} need a host or delivery`
              : ''}`
          : 'No upcoming Signups'}
        badgeCount={needsCount || undefined}
        onPress={() => open('signups')} />
      <ListRow icon="camera" title="Past service & pics"
        subtitle={`${data.past.length} past ${
          plural(data.past.length, 'Signup', 'Signups')} · ${
          data.photos.length} consented ${
          plural(data.photos.length, 'photo', 'photos')}`}
        onPress={() => open('history')} />
      <ListRow icon="people" title="Volunteers in rotation"
        subtitle={`${data.rotation.length} ${
          plural(data.rotation.length, 'family', 'families')} mapped${
          data.joined ? ' · you serve here' : ''}`}
        onPress={() => open('rotation')} />
      <ListRow icon="restaurant" title="Shelter menus"
        subtitle={data.menus.length
          ? data.menus.map((m) => m.name).join(', ')
          : 'No menus added yet'}
        onPress={() => open('menus')} />
      {data.permissions.can_edit ? (
        <ListRow icon="create" title="Edit shelter"
          subtitle="Name, address, meals, map location, contact"
          onPress={() => open('edit')} />
      ) : null}
      <PhotoStrip photos={data.photos} />
    </Screen>
  );
}

function ShelterAddressSection({ data }: { data: ShelterDetail }) {
  const navigation = useNavigation<Nav>();
  return (
    <Card>
      <Text style={typography.heading}>{data.name}</Text>
      <Text style={typography.body}>
        {data.address || 'Address missing. An organizer needs to add it.'}
      </Text>
      {data.notes ? (
        <Text style={typography.body}>{data.notes}</Text>
      ) : null}
      {data.contact ? (
        <Text style={typography.body}>
          Contact: {data.contact.name}
          {data.contact.phone ? ` · ${data.contact.phone}` : ''}
        </Text>
      ) : (
        <Text style={typography.small}>
          Shelter contact details are shown to the Signup team
          and organizers.
        </Text>
      )}
      {data.permissions.can_edit ? (
        <Button title="Edit shelter" variant="secondary"
          onPress={() => navigation.navigate('ShelterSection', {
            shelterId: data.shelter_id, section: 'edit',
            shelterName: data.name,
          })} />
      ) : null}
    </Card>
  );
}

function ShelterSignupsSection({ data, reload }: {
  data: ShelterDetail; reload: () => Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const slug = data.program?.slug;
  const [newTime, setNewTime] = useState('');
  // Until a date is typed, suggest the first Sunday still missing.
  const [typedDate, setTypedDate] = useState<string | undefined>();
  const newDate = typedDate
    ?? nextFreeSunday(data.upcoming.map((r) => r.date));
  const needing = data.upcoming.filter((r) => (r.needs ?? []).length);
  const filled = data.upcoming.filter((r) => !(r.needs ?? []).length);
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {data.permissions.can_manage_signups ? (
        <Card>
          <TextField required label="New Signup date (YYYY-MM-DD)"
            value={newDate} onChangeText={setTypedDate}
            hint={signupDateHint(newDate)}
            autoCapitalize="none" />
          <TextField label="Start time (optional, 24-hour HH:MM)"
            value={newTime} onChangeText={setNewTime} placeholder="14:30" />
          <Button title="Add a Signup" loading={busy}
            onPress={async () => {
              setNotice(undefined);
              const dateError = signupDateError(newDate);
              if (dateError) { setError(dateError); return; }
              if (newTime.trim() && !/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(newTime.trim())) {
                setError('Enter a time like 14:30 or leave it blank.');
                return;
              }
              setBusy(true); setError(undefined);
              try {
                await api.createShift({
                  ...(newTime.trim() ? { start_time: newTime.trim() } : {}),
                  shelter_id: data.shelter_id,
                  date: newDate.trim(),
                  meals_needed: data.meals_needed || undefined,
                });
                setNewTime(''); setTypedDate(undefined);
                setNotice(`Signup added for ${formatDate(newDate.trim())}.`);
                await reload();
              } catch (e) {
                setError(errText(e, 'Signup was not added.'));
              } finally { setBusy(false); }
            }} />
          <Button title="Generate Signups" variant="secondary"
            loading={busy}
            onPress={async () => {
              if (!slug) return;
              setBusy(true); setError(undefined); setNotice(undefined);
              try {
                const result = await api.generateSignups(
                  data.shelter_id);
                setNotice(result.created_count
                  ? `${result.created_count} Signups generated.`
                  : 'No new Signups were needed.');
                await reload();
              } catch (e) {
                setError(errText(e, 'Signups were not generated.'));
              } finally { setBusy(false); }
            }} />
        </Card>
      ) : null}
      {data.upcoming.length === 0 ? (
        <EmptyState title="No upcoming Signups"
          message="When a Signup is added here, it will show on this page." />
      ) : null}
      {needing.length ? (
        <Text style={typography.heading}>Needs help first</Text>
      ) : null}
      {needing.map((row) => (
        <SignupRowCard key={row.shift_id} row={row} showFamilies />
      ))}
      {filled.length ? (
        <Text style={typography.heading}>Coming up</Text>
      ) : null}
      {filled.map((row) => (
        <SignupRowCard key={row.shift_id} row={row} showFamilies />
      ))}
    </>
  );
}

function ShelterHistorySection({ data }: { data: ShelterDetail }) {
  return (
    <>
      <PhotoStrip photos={data.photos} />
      {data.past.length === 0 ? (
        <EmptyState title="No past service yet"
          message="Completed Signups and consented photos will show here." />
      ) : data.past.map((row) => (
        <SignupRowCard key={row.shift_id} row={row} showFamilies />
      ))}
    </>
  );
}

function ShelterRotationSection({ data, reload }: {
  data: ShelterDetail; reload: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Text style={typography.body}>
        Selecting a nearby shelter also maps shelters within
        10 miles. Leaving one shelter sticks; your family stays
        mapped to its other shelters.
      </Text>
      {data.rotation.length === 0 ? (
        <EmptyState title="No families in rotation yet"
          message="Families mapped to this shelter will show here." />
      ) : data.rotation.map((row) => (
        <Card key={row.mapping_id}>
          <FamilyLink familyId={row.id} name={row.name}
            avatarUrl={row.avatar_url} size={40}
            subtitle={[
              row.is_own_family ? 'Your family' : null,
              row.eligible ? null : 'Not offered Signups here',
              row.primary_phone ?? null,
            ].filter(Boolean).join(' · ') || undefined} />
          {data.permissions.can_manage_rotation
            && !row.is_own_family ? (
              <Button title={`Remove ${displayName(row.name)}`}
                variant="danger" disabled={busy}
                onPress={async () => {
                  const ok = await confirmAction(
                    `Remove ${displayName(row.name)}?`,
                    `They will no longer be offered Signups at ${data.name}.`,
                    'Remove from rotation');
                  if (!ok) return;
                  void act(async () => {
                    await api.removeShelterVolunteer(
                      data.shelter_id, row.id);
                    return 'Removed from rotation.';
                  });
                }} />
            ) : null}
        </Card>
      ))}
      {data.permissions.can_join_leave ? (
        <Button
          title={data.joined
            ? `Leave ${data.name}` : `Join ${data.name}`}
          variant={data.joined ? 'danger' : 'primary'}
          loading={busy}
          onPress={async () => {
            const ok = await confirmAction(
              data.joined
                ? `Leave ${data.name}?` : `Join ${data.name}?`,
              data.joined
                ? 'Your family stays mapped to its other shelters. '
                  + 'Leaving this shelter sticks.'
                : 'Nearby shelters within 10 miles are mapped too, '
                  + 'so your family can be offered Signups there.',
              data.joined ? 'Leave shelter' : 'Join shelter');
            if (!ok) return;
            void act(async () => {
              if (data.joined) {
                await api.leaveShelter(data.shelter_id);
                return `Left ${data.name}.`;
              }
              await api.joinShelter(data.shelter_id);
              return `Joined ${data.name} and nearby shelters.`;
            });
          }} />
      ) : null}
    </>
  );
}

function ShelterMenusSection({ data, reload }: {
  data: ShelterDetail; reload: () => Promise<void>;
}) {
  const library = useAsync(
    () => (data.permissions.can_manage_menus
      ? api.menus() : Promise.resolve([])),
    [data.permissions.can_manage_menus]);
  const [pickedId, setPickedId] = useState<Id | undefined>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(undefined); setNotice(undefined);
    try { setNotice(await fn()); await reload(); }
    catch (e) { setError(errText(e, 'That did not go through.')); }
    finally { setBusy(false); }
  };
  const attached = new Set(data.menus.map((m) => String(m.menu_item_id)));
  const available = (library.data ?? []).filter(
    (m) => !attached.has(String(m.id)));
  return (
    <>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {data.menus.length === 0 ? (
        <EmptyState title="No menus added yet"
          message="Menus for this shelter will show here." />
      ) : data.menus.map((menu) => (
        <Card key={menu.id}>
          <Text style={typography.bodyStrong}>{menu.name}</Text>
          {menu.description ? (
            <Text style={typography.body}>{menu.description}</Text>
          ) : null}
          <Text style={typography.small}>
            {[
              menu.category || null,
              menu.serves ? `${menu.serves} servings` : null,
              menu.notes || null,
            ].filter(Boolean).join(' · ')}
          </Text>
          {data.permissions.can_manage_menus ? (
            <Button title={`Remove ${menu.name}`} variant="danger"
              disabled={busy}
              onPress={async () => {
                const ok = await confirmAction(
                  `Remove ${menu.name}?`,
                  'Past Signups keep their menu record.',
                  'Remove menu');
                if (!ok) return;
                void act(async () => {
                  await api.removeShelterMenu(
                    data.shelter_id, menu.id);
                  return `${menu.name} removed.`;
                });
              }} />
          ) : null}
        </Card>
      ))}
      {data.permissions.can_manage_menus ? (
        <Card>
          <Text style={typography.heading}>Add a menu</Text>
          {available.length === 0 ? (
            <Text style={typography.small}>
              Every library menu is already added here.
            </Text>
          ) : available.map((menu) => (
            <Pressable key={menu.id} accessibilityRole="button"
              accessibilityLabel={`Select ${menu.name}`}
              onPress={() => setPickedId(menu.id)}>
              <Text style={typography.body}>
                {String(pickedId) === String(menu.id) ? '● ' : '○ '}
                {menu.name}
              </Text>
            </Pressable>
          ))}
          <Button title="Add selected menu" disabled={!pickedId}
            loading={busy}
            onPress={() => void act(async () => {
              if (!pickedId) return 'Pick a menu first.';
              await api.addShelterMenu(
                data.shelter_id, { menu_item_id: pickedId });
              setPickedId(undefined);
              return 'Menu added.';
            })} />
        </Card>
      ) : null}
    </>
  );
}

function ShelterEditSection({ data, reload }: {
  data: ShelterDetail; reload: () => Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const full = useAsync(
    () => api.shelter(data.shelter_id), [String(data.shelter_id)]);
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  if (!data.permissions.can_edit) {
    return <EmptyState title="Organizers edit shelters"
      message="Ask an organizer to update this shelter." />;
  }
  if (full.loading && !full.data) return <Loading />;
  const shelter = full.data;
  if (!shelter) {
    return <ErrorState message={full.error ?? 'Shelter not found.'}
      onRetry={() => void full.reload()} />;
  }
  const value = (key: string, fallback?: string | number | null) =>
    form[key] ?? String(fallback ?? '');
  const set = (key: string, v: string) =>
    setForm((f) => ({ ...f, [key]: v }));
  return (
    <Card>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <TextField label="Shelter name" value={value('name', shelter.name)}
        onChangeText={(v) => set('name', v)} />
      <TextField label="Address"
        value={value('address', shelter.address)}
        onChangeText={(v) => set('address', v)} />
      <TextField label="City" value={value('city', shelter.city)}
        onChangeText={(v) => set('city', v)} />
      <TextField label="Area (optional)"
        value={value('area', shelter.area)}
        onChangeText={(v) => set('area', v)} />
      <TextField label="Meals needed"
        value={value('meals_needed', shelter.meals_needed)}
        keyboardType="number-pad"
        onChangeText={(v) => set('meals_needed',
          v.replace(/[^0-9]/g, ''))} />
      <TextField label="Latitude (approximate, for nearby mapping)"
        value={value('latitude', shelter.latitude)}
        onChangeText={(v) => set('latitude', v)}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. 47.5810" />
      <TextField label="Longitude (approximate, for nearby mapping)"
        value={value('longitude', shelter.longitude)}
        onChangeText={(v) => set('longitude', v)}
        keyboardType="numbers-and-punctuation"
        placeholder="e.g. -122.1582" />
      <TextField label="Notes for volunteers"
        value={value('notes', shelter.notes)}
        onChangeText={(v) => set('notes', v)} />
      <TextField label="Drop-off instructions (Signup team only)"
        value={value('dropoff_instructions',
          shelter.dropoff_instructions)}
        onChangeText={(v) => set('dropoff_instructions', v)} />
      <TextField label="Contact name"
        value={value('contact_name', shelter.contact_name)}
        onChangeText={(v) => set('contact_name', v)} />
      <TextField label="Contact phone"
        value={value('contact_phone', shelter.contact_phone)}
        keyboardType="phone-pad"
        onChangeText={(v) => set('contact_phone', v)} />
      <Button title="Save shelter" loading={busy}
        onPress={async () => {
          setError(undefined); setNotice(undefined);
          const coords = parseCoordinates(
            value('latitude', shelter.latitude),
            value('longitude', shelter.longitude));
          if (coords.error !== undefined) {
            setError(coords.error); return;
          }
          const meals = value('meals_needed', shelter.meals_needed);
          if (!meals) {
            setError('Enter how many meals are needed.'); return;
          }
          setBusy(true);
          try {
            await api.updateShelter(data.shelter_id, {
              name: value('name', shelter.name).trim(),
              address: value('address', shelter.address).trim(),
              city: value('city', shelter.city).trim(),
              area: value('area', shelter.area).trim(),
              meals_needed: Number(meals),
              latitude: coords.latitude,
              longitude: coords.longitude,
              notes: value('notes', shelter.notes).trim(),
              dropoff_instructions: value(
                'dropoff_instructions',
                shelter.dropoff_instructions).trim(),
              contact_name: value(
                'contact_name', shelter.contact_name).trim(),
              contact_phone: value(
                'contact_phone', shelter.contact_phone).trim(),
            });
            setNotice('Shelter saved.');
            await reload();
            navigation.goBack();
          } catch (e) {
            setError(errText(e, 'Shelter did not save.'));
          } finally { setBusy(false); }
        }} />
    </Card>
  );
}

function ShelterClosureSection({ data, reload }: {
  data: ShelterDetail; reload: () => Promise<void>;
}) {
  const navigation = useNavigation<Nav>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  if (!data.permissions.can_close_reopen) {
    return (
      <Card>
        <Text style={typography.heading}>
          {data.name} is {data.is_active ? 'open' : 'closed'}
        </Text>
        <Text style={typography.body}>
          Organizers close and reopen shelters.
        </Text>
      </Card>
    );
  }
  return (
    <Card>
      <Text style={typography.heading}>
        {data.name} is {data.is_active ? 'open' : 'closed'}
      </Text>
      <Text style={typography.body}>
        {data.is_active
          ? `Closing cancels ${data.upcoming.length} upcoming ${
            plural(data.upcoming.length, 'Signup', 'Signups')} `
            + 'and tells the Signup teams. History stays.'
          : 'Reopening makes this shelter available for Signups again.'}
      </Text>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button
        title={data.is_active ? 'Close shelter' : 'Reopen shelter'}
        variant={data.is_active ? 'danger' : 'primary'}
        loading={busy}
        onPress={async () => {
          const ok = await confirmAction(
            data.is_active
              ? `Close ${data.name}?` : `Reopen ${data.name}?`,
            data.is_active
              ? 'Upcoming Signups are cancelled and Signup teams '
                + 'are told. This can be reopened later.'
              : 'Volunteers mapped here can be offered Signups again.',
            data.is_active ? 'Close shelter' : 'Reopen shelter');
          if (!ok) return;
          setBusy(true); setError(undefined); setNotice(undefined);
          try {
            if (data.is_active) {
              await api.shelterClosure(
                data.shelter_id, 'Closed from Shelter details');
              setNotice(`${data.name} is closed.`);
            } else {
              await api.updateShelter(
                data.shelter_id, { is_active: true });
              setNotice(`${data.name} is open again.`);
            }
            await reload();
            navigation.goBack();
          } catch (e) {
            setError(errText(e, 'That did not go through.'));
          } finally { setBusy(false); }
        }} />
    </Card>
  );
}

export function ShelterSectionScreen({ route }: {
  route: { params: { shelterId: Id; section: ShelterSection;
    shelterName?: string } };
}) {
  const { shelterId, section } = route.params;
  const detail = useShelterDetail(shelterId);
  const data = detail.data;
  if (detail.loading && !data) {
    return <Screen><Loading /></Screen>;
  }
  if (!data) {
    return (
      <Screen>
        <ErrorState message={detail.error ?? 'Shelter not found.'}
          onRetry={() => void detail.reload()} />
      </Screen>
    );
  }
  return (
    <Screen onRefresh={() => void detail.reload()}
      refreshing={detail.refreshing}>
      <Text style={typography.title}>
        {SHELTER_SECTION_TITLES[section]}
      </Text>
      <ShelterLink shelterId={data.shelter_id} name={data.name}
        subtitle={[data.city, data.status_label]
          .filter(Boolean).join(' · ')} />
      {section === 'address' ? (
        <ShelterAddressSection data={data} />
      ) : section === 'signups' ? (
        <ShelterSignupsSection data={data} reload={detail.reload} />
      ) : section === 'history' ? (
        <ShelterHistorySection data={data} />
      ) : section === 'rotation' ? (
        <ShelterRotationSection data={data} reload={detail.reload} />
      ) : section === 'menus' ? (
        <ShelterMenusSection data={data} reload={detail.reload} />
      ) : section === 'edit' ? (
        <ShelterEditSection data={data} reload={detail.reload} />
      ) : section === 'closure' ? (
        <ShelterClosureSection data={data} reload={detail.reload} />
      ) : (
        <ShelterSignupsSection data={data} reload={detail.reload} />
      )}
    </Screen>
  );
}
