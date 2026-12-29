import React from 'react';
import { Text } from 'react-native';
import type { Id } from '../api/types';
import { Card, Screen } from '../components/ui';
import { ThankYouPostEditor } from '../components/ThankYouPostEditor';
import { typography } from '../theme';

/**
 * Signup detail > Thank-you post subpage. The editor itself is the
 * same component the Thank-you queue Ready card embeds, so select /
 * order / delete pics and the stored message behave identically in
 * both places. The section=post deep link opens this on top of the
 * Signup landing; back returns there.
 */
export function ThankYouPostEditorScreen({ route }: {
  route: { params: { shiftId: Id } };
}) {
  return (
    <Screen>
      <Text style={typography.title}>Edit thank-you post</Text>
      <Text style={typography.body}>
        Choose the pics and message, share them, then mark posted.
      </Text>
      <Card>
        <ThankYouPostEditor key={String(route.params.shiftId)}
          shiftId={route.params.shiftId} />
      </Card>
    </Screen>
  );
}
