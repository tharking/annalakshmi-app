import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { MainStackParamList } from '../navigation/types';
import { typography } from '../theme';
import { historyChips, type HistoryChipInput } from '../utils/historyGroups';
import { Button, Card, Chip } from './ui';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/**
 * One service-history row for every history list (Kamal,
 * Dec 31 2026): status/auto chips, at most one primary button
 * (server-decided next_action), and an obvious
 * "View Signup details ›" button on every row that has a Signup.
 * Imported past service has no shiftId and no buttons.
 */
export function HistorySignupCard({
  title, subtitle, shiftId, row, children,
}: {
  title: string;
  subtitle?: string;
  shiftId?: string;
  row: HistoryChipInput & { consentedPhotoCount?: number };
  children?: React.ReactNode;
}) {
  const navigation = useNavigation<Nav>();
  const chips = historyChips(row);
  const picsNote = row.lifecycleStage === 'waiting_for_pics'
    ? (row.consentedPhotoCount
      ? `${row.consentedPhotoCount} pics shared`
      : 'no pics yet')
    : null;
  const openDetails = shiftId
    ? () => navigation.navigate('SignupDetail', { shiftId })
    : undefined;
  return (
    <Card>
      <Pressable accessibilityRole={openDetails ? 'button' : undefined}
        accessibilityLabel={openDetails
          ? `${title}. View Signup details.` : title}
        onPress={openDetails}>
        <Text style={typography.bodyStrong}>{title}</Text>
        {subtitle ? (
          <Text style={typography.small}>{subtitle}</Text>
        ) : null}
      </Pressable>
      {chips.length || picsNote ? (
        <View style={{
          flexDirection: 'row', flexWrap: 'wrap', gap: 6,
        }}>
          {chips.map((chip) => <Chip key={chip} label={chip} />)}
          {picsNote ? <Chip label={picsNote} /> : null}
        </View>
      ) : null}
      {children}
      {shiftId && row.nextAction === 'complete_signup' ? (
        <Button title="Complete Signup"
          onPress={() => navigation.navigate('CompleteSignup',
            { shiftId })} />
      ) : null}
      {shiftId && row.nextAction === 'review_thank_you' ? (
        <Button title="Review thank-you post"
          onPress={() => navigation.navigate('SignupDetail',
            { shiftId, section: 'post' })} />
      ) : null}
      {shiftId ? (
        <Button title="View Signup details ›" variant="secondary"
          onPress={() => navigation.navigate('SignupDetail',
            { shiftId })} />
      ) : null}
    </Card>
  );
}
