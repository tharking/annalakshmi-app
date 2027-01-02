import React, { useState } from 'react';
import { Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type { Id, ReplacementSummary } from '../api/types';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { formatDate } from '../utils/format';
import { Button, Card, Notice, TextLink, confirmAction } from './ui';
import { openSignup } from '../utils/openSignup';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** One substitute flow, every surface (Kamal, Jan 1 2027):
 * Home, Signup detail landing, People & roles, Signups list.
 * States: not asked -> looking -> offer received -> done.
 * The requesting family keeps the Signup until a substitute
 * confirms, so the shelter is never left without food. */
export function SubstituteCard({ shiftId, offerId, replacement,
  canManage = false, onChanged, onDetail = false }: {
  shiftId: Id;
  /** True only on the Signup detail / People page itself, where
   * the action page opens directly on top of the detail. From a
   * listing (Home, Signups) taps route via openSignup so the
   * detail lands first and Back returns to it. */
  /** Viewer's accepted offer, when they hold a role. */
  offerId?: Id | null;
  replacement?: ReplacementSummary | null;
  canManage?: boolean;
  onChanged?: () => void;
  onDetail?: boolean;
}) {
  const navigation = useNavigation<Nav>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true); setError(undefined);
    try {
      await fn();
      setNotice(done);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'That did not go through. Try again.');
    } finally { setBusy(false); }
  };

  if (!replacement && !offerId) return null;

  const askAll = async () => {
    if (!offerId) return;
    const ok = await confirmAction('Find a substitute?',
      'We will ask other volunteers to take this Signup. Your '
      + 'family keeps it until a substitute confirms, so the '
      + 'shelter is never left without food.',
      'Ask all volunteers');
    if (!ok) return;
    await run(() => api.requestReplacement(offerId),
      'We are looking for a substitute. You keep this Signup '
      + 'until another family confirms.');
  };

  const cancel = async () => {
    if (!replacement) return;
    const mine = replacement.is_mine;
    const ok = await confirmAction(
      'Cancel looking for a substitute?',
      mine ? 'Your family keeps this Signup.'
        : 'The family who requested a substitute keeps this Signup.',
      mine ? 'Keep our Signup' : 'Cancel request');
    if (!ok) return;
    await run(() => api.cancelReplacement(replacement.id),
      mine ? 'Cancelled. Your family keeps this Signup.'
        : 'Substitute request cancelled.');
  };

  return (
    <Card>
      <Text style={typography.heading}>
        {!replacement ? "Can't make it?"
          : replacement.status === 'claimed'
            ? 'Substitute offered'
            : 'Looking for a substitute'}
      </Text>
      {!replacement ? (
        <>
          <Text style={typography.small}>
            Pick contributors on this Signup or friends to take
            over your role, or ask all volunteers. You keep this
            Signup until another family confirms.
          </Text>
          <Button title="Find a substitute" loading={busy}
            onPress={() => onDetail
              ? navigation.navigate('SignupPeople', { shiftId })
              : openSignup(navigation, shiftId, 'people')} />
          <TextLink title="Ask all volunteers" disabled={busy}
            onPress={() => void askAll()} />
        </>
      ) : replacement.status === 'claimed'
        && (replacement.is_mine || canManage) ? (
        <>
          <Text style={typography.body}>
            {replacement.claimant_family_name ?? 'A family'}{' '}
            offered to take over.
          </Text>
          <Button loading={busy}
            title={`Confirm ${replacement.claimant_family_name
              ?? 'substitute'}`}
            onPress={() => void run(
              () => api.confirmReplacement(replacement.id),
              'Substitute confirmed. Thank you for letting us '
              + 'know early.')} />
          <TextLink title="Keep looking" disabled={busy}
            onPress={() => void run(
              () => api.declineReplacementClaim(replacement.id),
              'Declined. We are still looking for a substitute.')} />
        </>
      ) : (
        <>
          <Text style={typography.small}>
            {replacement.is_mine
              ? 'Your family keeps this Signup until another '
                + 'family confirms.'
              : `${replacement.requested_by_family_name} is `
                + 'looking for a substitute.'}
            {replacement.asked_count
              ? ` Asked ${replacement.asked_count} `
                + `${replacement.asked_count === 1
                  ? 'family' : 'families'}.`
              : ''}
            {replacement.requested_at
              ? ` Since ${formatDate(
                replacement.requested_at.slice(0, 10))}.`
              : ''}
          </Text>
          {replacement.is_mine ? (
            <Button title="Ask more families" variant="secondary"
              loading={busy}
              onPress={() => onDetail
                ? navigation.navigate('SignupPeople', { shiftId })
                : openSignup(navigation, shiftId, 'people')} />
          ) : null}
          {canManage ? (
            <Button title="Assign someone else"
              variant="secondary" loading={busy}
              onPress={() => onDetail
                ? navigation.navigate('ShiftManage', { shiftId })
                : openSignup(navigation, shiftId, 'invites')} />
          ) : null}
          {(replacement.is_mine || canManage) ? (
            <TextLink danger disabled={busy}
              title={replacement.is_mine
                ? 'Cancel search — we can serve after all'
                : 'Cancel substitute request'}
              onPress={() => void cancel()} />
          ) : null}
        </>
      )}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <View />
    </Card>
  );
}
