import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { InviteStatusRow } from '../api/types';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { displayName } from '../utils/displayName';
import { formatDate } from '../utils/format';
import { FamilyLink } from './EntityLinks';
import { Card, Chip, TextLink } from './ui';

type Nav = NativeStackNavigationProp<MainStackParamList>;
type Filter = 'all' | 'pending' | 'accepted' | 'declined' | 'expired';

const FILTERS: [Filter, string][] = [
  ['all', 'All'], ['pending', 'Pending'], ['accepted', 'Accepted'],
  ['declined', 'Declined'], ['expired', 'Expired'],
];

export const inviteRoleLabel = (role?: string | null) => ({
  cook: 'Host', contributor: 'Contributor', delivery: 'Delivery',
  cook_delivery: 'Any role',
}[role ?? ''] ?? 'Any role');

export const inviteSourceLabel = (row: InviteStatusRow) => (
  row.source === 'auto' ? 'Auto'
    : row.source === 'organizer'
      ? `Organizer${row.invited_by ? ` ${row.invited_by}` : ''}`
      : row.source === 'link' ? 'Link'
        : row.source === 'manual' ? 'Signed up'
          : 'Invite');

export const inviteOutcomeLabel = (row: InviteStatusRow) => (
  row.kind === 'auto_cancel'
    ? `Auto-cancelled · ${(row.cancel_reason ?? '')
      .replace(/_/g, ' ')}`
    : row.status === 'pending' ? 'Pending'
      : row.status === 'accepted'
        ? `Accepted as ${inviteRoleLabel(
          row.accepted_role ?? row.role)}`
        : row.status === 'skipped' ? 'Skipped'
          : row.status === 'alternate' ? 'Took another date'
            : row.status === 'withdrawn' ? 'Withdrawn'
              : row.status === 'expired' ? 'Expired'
                : 'Declined');

const matchesFilter = (row: InviteStatusRow, filter: Filter) => (
  filter === 'all' ? true
    : filter === 'declined'
      ? ['declined', 'skipped', 'alternate', 'withdrawn']
        .includes(row.status)
      : row.status === filter);

/**
 * Organizer invite-history timeline (chronological): date,
 * family (tap = family page), source, role invited, reminders,
 * outcome + date, ending with the auto-cancel event. On a
 * family page each row also names its Signup (tap = Signup).
 * Volunteers only ever receive their own rows from the API.
 */
export function InviteHistory({ rows, showSignup = false,
  onWithdraw, busy = false }: {
  rows: InviteStatusRow[];
  showSignup?: boolean;
  onWithdraw?: (row: InviteStatusRow) => void;
  busy?: boolean;
}) {
  const navigation = useNavigation<Nav>();
  const [filter, setFilter] = useState<Filter>('all');
  const shown = rows.filter((row) => matchesFilter(row, filter));
  return (
    <Card>
      <Text style={typography.heading}>Invite history</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {FILTERS.map(([key, label]) => (
          <Chip key={key} label={label} selected={filter === key}
            onPress={() => setFilter(key)} />
        ))}
      </View>
      {shown.length === 0 ? (
        <Text style={typography.small}>
          No invites in this view yet.
        </Text>
      ) : shown.map((row) => (
        <View key={String(row.id)} style={{ gap: 2 }}>
          {row.kind === 'auto_cancel' ? (
            <Text style={typography.bodyStrong}>
              {formatDate((row.cancelled_at ?? row.offered_at)
                ?.slice(0, 10))} · {inviteOutcomeLabel(row)}
            </Text>
          ) : (
            <>
              <FamilyLink familyId={row.family_id}
                name={displayName(row.family_name, 'A family')}
                avatarUrl={row.family_avatar_url} size={32}
                subtitle={[
                  formatDate(row.offered_at?.slice(0, 10)),
                  inviteSourceLabel(row),
                  `invited as ${inviteRoleLabel(row.invited_role)}`,
                  row.reminders_sent
                    ? `${row.reminders_sent} reminder${
                      row.reminders_sent === 1 ? '' : 's'}`
                    : null,
                ].filter(Boolean).join(' · ')} />
              <Text style={typography.small}>
                {inviteOutcomeLabel(row)}
                {row.status !== 'pending' && row.responded_at
                  ? ` · ${formatDate(row.responded_at.slice(0, 10))}`
                  : row.status === 'pending' && row.expires_at
                    ? ` · expires ${formatDate(
                      row.expires_at.slice(0, 10))}`
                    : ''}
              </Text>
            </>
          )}
          {showSignup && row.shift_id ? (
            <Pressable accessibilityRole="button"
              accessibilityLabel={`Open Signup ${row.shelter_name ?? ''} ${row.date ?? ''}`}
              onPress={() => navigation.navigate('SignupDetail', {
                shiftId: row.shift_id!,
              })}
              style={{ minHeight: 44, justifyContent: 'center' }}>
              <Text style={typography.small}>
                {row.shelter_name ?? 'Signup'}
                {row.date ? ` · ${formatDate(row.date)}` : ''} ›
              </Text>
            </Pressable>
          ) : null}
          {onWithdraw && row.status === 'pending' ? (
            <TextLink title="Withdraw invite" disabled={busy}
              onPress={() => onWithdraw(row)} />
          ) : null}
        </View>
      ))}
    </Card>
  );
}
