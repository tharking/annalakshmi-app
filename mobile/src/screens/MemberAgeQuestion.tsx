import React from 'react';
import { Pressable, Text, View } from 'react-native';
import { colors, typography } from '../theme';

export function MemberAgeQuestion({ value, onChange, disabled }: {
  value?: boolean | null;
  onChange: (answer: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <View style={{ gap: 6 }}>
      <Text style={typography.body}>Child under 18? (required)</Text>
      <View accessibilityRole="radiogroup" accessibilityLabel="Child under 18?"
        style={{ flexDirection: 'row', gap: 12 }}>
        {[true, false].map((answer) => {
          const label = answer ? 'Yes' : 'No';
          const checked = value === answer;
          return (
            <Pressable key={label} accessibilityRole="radio"
              accessibilityLabel={label} accessibilityState={{ checked, disabled }}
              disabled={disabled} onPress={() => onChange(answer)}
              style={{ minHeight: 44, minWidth: 80, padding: 10,
                alignItems: 'center', justifyContent: 'center', borderRadius: 12,
                borderWidth: checked ? 2 : 1, borderColor: colors.purple }}>
              <Text style={typography.body}>{checked ? '\u2713 ' : ''}{label}</Text>
            </Pressable>
          );
        })}
      </View>
      {disabled ? <Text style={typography.small}>
        This adult signs in with their own number.
      </Text> : null}
    </View>
  );
}
