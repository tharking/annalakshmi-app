import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  HomeCoordinatorShelter, HomeSupervisorShelter, Shelter,
} from '../api/types';
import { useFeedLayout } from '../components/SewaFeed';
import {
  AppIcon, Button, Card, Chip, EmptyState, ErrorState, Loading,
  Screen, ScreenHeader,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts } from '../theme';
import { formatDate } from '../utils/format';
import { shelterIssueGroup } from '../utils/feedLogic';
import { missingCoordinatesText } from '../utils/nearbyShelters';
import { openSignup } from '../utils/openSignup';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const plural = (n: number, one: string, many: string) =>
  (n === 1 ? one : many);

interface ShelterRow {
  shelter: Shelter;
  /** True when the row came from the shelters list, which
   * carries coordinates; summary-only rows cannot be judged. */
  coordsKnown?: boolean;
  sup?: HomeSupervisorShelter;
  coord?: HomeCoordinatorShelter;
}
interface Issue {
  key: string; label: string; onPress: () => void;
}

/** Shelters, grouped by what needs doing: needs attention, on
 * track, closed. This replaces the shelter lists that used to sit
 * on Home and at the bottom of Manage — the Home shelters tile,
 * the Manage shelters tile, and the Manage Shelters row all land
 * here. Every issue line goes to the exact screen/section where
 * that job is done; the card itself opens Manage shelter. */
export function ShelterIssuesScreen() {
  const navigation = useNavigation<Nav>();
  const layout = useFeedLayout();
  const {
    currentProgram, isSupervisor, coordinatorShelterIds,
    organizerShelterIds,
  } = useAuth();
  const slug = currentProgram?.slug;
  const data = useAsync(async () => {
    if (!slug) return undefined;
    const [shelters, summary] = await Promise.all([
      api.shelters(slug, true), api.homeSummary(slug),
    ]);
    // Carry the slug so a program switch never renders the
    // previous program's shelters while the new load runs.
    return { slug, shelters, summary };
  }, [slug]);

  if (!currentProgram || !slug) {
    return (
      <Screen>
        <EmptyState title="Choose where you serve first"
          message="Pick your group, then your shelters appear here."
          actionTitle="Choose where you serve"
          onAction={() => navigation.navigate('ProgramSelect')} />
      </Screen>
    );
  }
  const loaded = data.data?.slug === slug ? data.data : undefined;
  const summary = loaded?.summary;
  const supRows = summary?.supervisor?.shelters ?? [];
  const coordRows = summary?.coordinator?.shelters ?? [];
  const scopeIds = new Set([
    ...coordinatorShelterIds, ...organizerShelterIds,
    ...coordRows.map((r) => String(r.shelter.id)),
  ]);
  const rowsById = new Map<string, ShelterRow>();
  for (const shelter of loaded?.shelters ?? []) {
    if (!isSupervisor && !scopeIds.has(String(shelter.id))) continue;
    rowsById.set(String(shelter.id), { shelter, coordsKnown: true });
  }
  for (const sup of supRows) {
    const row = rowsById.get(String(sup.shelter.id));
    if (row) row.sup = sup;
    else if (isSupervisor) {
      rowsById.set(String(sup.shelter.id), {
        shelter: { ...sup.shelter, is_active: true }, sup,
      });
    }
  }
  for (const coord of coordRows) {
    const row = rowsById.get(String(coord.shelter.id));
    if (row) row.coord = coord;
    else {
      rowsById.set(String(coord.shelter.id), {
        shelter: { ...coord.shelter, is_active: true }, coord,
      });
    }
  }
  const rows = [...rowsById.values()]
    .sort((a, b) => a.shelter.name.localeCompare(b.shelter.name));

  const issuesFor = (row: ShelterRow): Issue[] => {
    const { shelter, sup, coord } = row;
    const manage = (section?: 'Signups' | 'asks to serve'
      | 'volunteers' | 'menus' | 'closure') => () =>
      navigation.navigate('ShelterManage', {
        shelterId: shelter.id, shelterName: shelter.name,
        ...(section ? { section } : {}),
      });
    if (shelter.is_active === false) {
      return [{
        key: 'closed', label: 'Closed — tap to reopen',
        onPress: manage('closure'),
      }];
    }
    const issues: Issue[] = [];
    if (row.coordsKnown && missingCoordinatesText(shelter)) {
      issues.push({
        key: 'coordinates',
        label: 'Add coordinates to auto-map nearby families',
        onPress: () => navigation.navigate('ShelterEdit',
          { shelterId: shelter.id }),
      });
    }
    if (shelter.address_missing ?? !shelter.address?.trim()) {
      issues.push({
        key: 'address', label: 'Address missing — Add address',
        onPress: () => navigation.navigate('ShelterEdit',
          { shelterId: shelter.id }),
      });
    }
    for (const attention of sup?.attention ?? []) {
      if (attention.startsWith('Unfilled shift')) continue;
      if (attention === 'No organizer yet') {
        issues.push({
          key: 'organizer', label: 'No organizer yet — Add organizer',
          onPress: () => navigation.navigate('ProgramSettings'),
        });
      } else if (attention === 'No upcoming shifts published') {
        issues.push({
          key: 'no-signups',
          label: 'No upcoming Signups published — Add or generate Signups',
          onPress: manage('Signups'),
        });
      } else {
        issues.push({
          key: `attention-${attention}`, label: attention,
          onPress: manage(),
        });
      }
    }
    const upcoming = sup?.upcoming_shifts ?? coord?.upcoming_shifts;
    if (upcoming === 0 && !sup) {
      issues.push({
        key: 'no-signups',
        label: 'No upcoming Signups published — Add or generate Signups',
        onPress: manage('Signups'),
      });
    }
    const unfilled = Math.max(
      sup?.upcoming_unfilled_count ?? 0,
      coord?.upcoming_unfilled_count ?? 0);
    const nextSlot = coord?.next_available_slot
      ?? sup?.next_available_slot;
    if (unfilled > 0) {
      issues.push({
        key: 'unfilled',
        label: `${unfilled} ${plural(unfilled, 'Signup', 'Signups')} `
          + 'still need a family in the next 8 weeks'
          + (nextSlot ? ` · next ${formatDate(nextSlot.date)}` : ''),
        onPress: nextSlot
          ? () => navigation.navigate('SignupDetail',
            { shiftId: nextSlot.shift_id, section: 'invites' })
          : () => navigation.navigate('Tabs', {
            screen: 'Shifts',
            params: {
              filter: 'open', shelterId: String(shelter.id),
              resetAt: Date.now(),
            },
          }),
      });
    }
    const asks = Math.max(
      sup?.queue.applications_pending ?? 0,
      coord?.queue.applications_pending ?? 0);
    if (asks > 0) {
      issues.push({
        key: 'asks',
        label: `${asks} ${plural(asks, 'family', 'families')} asked `
          + `to serve at ${shelter.name} and `
          + `${plural(asks, 'is', 'are')} waiting for your reply`,
        onPress: manage('asks to serve'),
      });
    }
    if (coord?.recognition_pending_count) {
      const n = coord.recognition_pending_count;
      issues.push({
        key: 'recognition',
        label: `${n} thank-you ${plural(n, 'post', 'posts')} to `
          + `approve for ${shelter.name}`,
        onPress: () => navigation.navigate('RecognitionQueue', {
          shelterId: shelter.id, shelterName: shelter.name,
          tab: 'approve',
        }),
      });
    }
    for (const item of coord?.party_host_pending.items ?? []) {
      if (item.pending_join_requests > 0) {
        issues.push({
          key: `party-${item.party_id}`,
          label: `${item.pending_join_requests} `
            + `${plural(item.pending_join_requests, 'family', 'families')} `
            + `waiting for ${item.host_family_name} to reply — `
            + `${item.title}, ${formatDate(item.date)}`,
          onPress: () => navigation.navigate('PartyDetail',
            { partyId: item.party_id }),
        });
      }
    }
    const needingMenu = coord?.party_host_pending.parties_needing_menu ?? 0;
    if (needingMenu > 0) {
      const firstMenu = (coord?.party_host_pending.items ?? [])
        .find((item) => item.needs_menu && item.shift_id);
      issues.push({
        key: 'menu',
        label: `${needingMenu} cook-together `
          + `${plural(needingMenu, 'Signup', 'Signups')} at `
          + `${shelter.name} without a menu`
          + (firstMenu ? ` · first ${formatDate(firstMenu.date)}` : ''),
        // One named Signup opens exact; a queue with no shift id
        // in the payload falls back to the filtered list.
        onPress: firstMenu
          ? () => openSignup(navigation, firstMenu.shift_id, 'menu')
          : () => navigation.navigate('Tabs', {
            screen: 'Shifts',
            params: {
              filter: 'cook', role: 'together',
              shelterId: String(shelter.id), resetAt: Date.now(),
            },
          }),
      });
    }
    const needingPics = coord?.party_host_pending.parties_needing_photos ?? 0;
    if (needingPics > 0) {
      issues.push({
        key: 'pics',
        label: `${needingPics} cook-together `
          + `${plural(needingPics, 'Signup', 'Signups')} at `
          + `${shelter.name} waiting for pics`,
        onPress: () => navigation.navigate('RecognitionQueue', {
          shelterId: shelter.id, shelterName: shelter.name,
          tab: 'waiting',
        }),
      });
    }
    return issues;
  };

  const grouped = {
    attention: [] as { row: ShelterRow; issues: Issue[] }[],
    on_track: [] as { row: ShelterRow; issues: Issue[] }[],
    closed: [] as { row: ShelterRow; issues: Issue[] }[],
  };
  for (const row of rows) {
    const issues = issuesFor(row);
    grouped[shelterIssueGroup(row.shelter.is_active, issues.length)]
      .push({ row, issues });
  }

  const renderRow = ({ row, issues }: {
    row: ShelterRow; issues: Issue[];
  }) => {
    const { shelter, sup, coord } = row;
    const group = shelterIssueGroup(shelter.is_active, issues.length);
    const queue = coord?.queue ?? sup?.queue;
    const served = coord?.served ?? sup?.served;
    const info = [
      [shelter.city, shelter.area].filter(Boolean).join(' · '),
      shelter.meals_needed ? `${shelter.meals_needed} meals` : '',
      queue ? `${queue.queued_volunteers} ${
        plural(queue.queued_volunteers, 'family', 'families')
      } in rotation` : '',
      served ? `${served.meals_last_12m} meals credited (12 mo)` : '',
      sup?.coordinators?.length
        ? `Organizer: ${sup.coordinators.join(', ')}` : '',
      group === 'on_track'
        ? (sup?.next_service_date
          ? `Next service ${formatDate(sup.next_service_date)}`
          : 'All upcoming Signups have a family')
        : '',
    ].filter(Boolean).join(' · ');
    return (
      <Card key={String(shelter.id)}
        accent={group === 'attention' ? 'maroon'
          : group === 'on_track' ? 'green' : 'none'}>
        <Pressable accessibilityRole="button"
          accessibilityLabel={`${shelter.name}. ${
            group === 'attention' ? 'Needs attention. '
              : group === 'closed' ? 'Closed. ' : 'On track. '
          }Manage ${shelter.name}`}
          onPress={() => navigation.navigate('ShelterManage', {
            shelterId: shelter.id, shelterName: shelter.name,
            ...(group === 'closed'
              ? { section: 'closure' as const } : {}),
          })}
          style={({ pressed }) => [{
            flexDirection: 'row', alignItems: 'center',
            gap: layout.gap, minHeight: layout.tap,
          }, pressed && { opacity: 0.8 }]}>
          <Text style={{ flex: 1, fontFamily: fonts.bold,
            color: colors.text, fontSize: layout.title }}>
            {shelter.name}
          </Text>
          <Chip label={group === 'attention' ? 'Needs attention'
            : group === 'closed' ? 'Closed' : 'On track'}
            selected={group === 'on_track'} />
          <AppIcon name="chevron-forward" size={layout.icon}
            color={colors.purple} />
        </Pressable>
        {info ? (
          <Text style={{ fontFamily: fonts.regular,
            color: colors.muted, fontSize: layout.small }}>{info}</Text>
        ) : null}
        {issues.map((issue) => (
          <Pressable key={issue.key} accessibilityRole="button"
            accessibilityLabel={`${shelter.name}: ${issue.label}`}
            onPress={issue.onPress}
            style={({ pressed }) => [{
              flexDirection: 'row', alignItems: 'center',
              gap: layout.gap, minHeight: layout.tap,
              paddingVertical: layout.gap / 2,
            }, pressed && { opacity: 0.8 }]}>
            <AppIcon name="alert-circle-outline" size={layout.icon}
              color={colors.warning} />
            <Text style={{ flex: 1, fontFamily: fonts.semibold,
              color: colors.text, fontSize: layout.body }}>
              {issue.label}
            </Text>
            <AppIcon name="chevron-forward" size={layout.icon}
              color={colors.purple} />
          </Pressable>
        ))}
        <Button title={`Manage ${shelter.name}`} variant="secondary"
          onPress={() => navigation.navigate('ShelterManage', {
            shelterId: shelter.id, shelterName: shelter.name,
            ...(group === 'closed'
              ? { section: 'closure' as const } : {}),
          })} />
      </Card>
    );
  };

  const section = (
    title: string,
    entries: { row: ShelterRow; issues: Issue[] }[],
  ) => (entries.length ? (<>
    <Text accessibilityRole="header" style={{
      fontFamily: fonts.bold, color: colors.text,
      fontSize: layout.title, marginTop: layout.gap / 2,
    }}>{title} ({entries.length})</Text>
    {entries.map(renderRow)}
  </>) : null);

  return (
    <Screen onRefresh={() => void data.reload()}
      refreshing={data.refreshing}>
      <ScreenHeader eyebrow="Organizer"
        title={isSupervisor ? 'Shelters' : 'Your shelters'}
        subtitle="What needs attention, what is on track, and closed shelters." />
      {isSupervisor ? (
        <Button title="Add a shelter" variant="secondary"
          onPress={() => navigation.navigate('ShelterEdit', {})} />
      ) : null}
      {!loaded && data.loading ? <Loading />
        : data.error && !loaded ? (
          <ErrorState message={data.error} onRetry={data.reload} />
        )
        : rows.length === 0 ? (
          <EmptyState title={isSupervisor
            ? 'No shelters yet' : 'No shelter assigned to you yet'}
            message={isSupervisor
              ? 'Add your first shelter to start scheduling Signups.'
              : 'Ask an organizer to add your shelter, then Signups you organize appear here.'}
            actionTitle={isSupervisor ? 'Add a shelter' : 'See Signups'}
            onAction={() => (isSupervisor
              ? navigation.navigate('ShelterEdit', {})
              : navigation.navigate('Tabs', {
                screen: 'Shifts', params: { filter: 'needs' },
              }))} />
        ) : (<>
          {section('Needs attention', grouped.attention)}
          {section('On track', grouped.on_track)}
          {section('Closed', grouped.closed)}
        </>)}
      <View />
    </Screen>
  );
}
