import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { Id, SignupActionItem } from '../api/types';
import type {
  MainStackParamList, SignupSection,
} from '../navigation/types';
import { colors, fonts, typography } from '../theme';
import { openSignup } from '../utils/openSignup';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/** Server action-item section -> detail subpage. Substitute
 * lives on the landing itself (SubstituteCard); complete opens
 * Wrap up (CompleteSignup) on top of the detail. */
export function actionItemSection(
  item: SignupActionItem): SignupSection | undefined {
  switch (item.section) {
    case 'people': return 'people';
    case 'menu': return 'menu';
    case 'post': return 'post';
    case 'substitute': return 'substitute';
    case 'complete': return 'wrapup';
    default: return undefined;
  }
}

/** Needs-attention flag lines (Kamal, Jan 1 2027): the same
 * server-computed list on the Home hero and the Signup detail
 * landing, each line tappable to where the work is done. */
export function ActionItemsList({ items, shiftId, dark = false,
  max = 3 }: {
  items?: SignupActionItem[] | null;
  shiftId: Id;
  /** On the purple Home hero. */
  dark?: boolean;
  max?: number;
}) {
  const navigation = useNavigation<Nav>();
  const list = items ?? [];
  const shown = list.slice(0, max);
  const extra = list.length - shown.length;
  const textColor = dark ? '#FFFFFF' : colors.text;
  const mutedColor = dark ? '#D9C8EC' : colors.muted;
  if (!list.length) {
    return (
      <Text style={[typography.small, { color: mutedColor }]}>
        All set ✓
      </Text>
    );
  }
  return (
    <View style={styles.wrap}>
      <Text style={[styles.eyebrow, { color: mutedColor }]}>
        NEEDS ATTENTION
      </Text>
      {shown.map((item) => (
        <Pressable key={`${item.kind}-${item.label}`}
          accessibilityRole="button"
          accessibilityLabel={item.label}
          onPress={() => openSignup(
            navigation, shiftId, actionItemSection(item))}
          style={({ pressed }) => [styles.line,
            pressed && styles.pressed]}>
          <Text style={[styles.flag,
            item.severity === 'urgent' && styles.flagUrgent]}>
            {item.severity === 'urgent' ? '●' : '○'}
          </Text>
          <Text style={[typography.body, styles.flex,
            { color: textColor }]}>{item.label}</Text>
          <Text style={[typography.body, { color: mutedColor }]}>
            ›
          </Text>
        </Pressable>
      ))}
      {extra > 0 ? (
        <Pressable accessibilityRole="button"
          accessibilityLabel={`${extra} more in Signup details`}
          onPress={() => openSignup(navigation, shiftId)}
          style={({ pressed }) => [styles.line,
            pressed && styles.pressed]}>
          <Text style={[typography.small, styles.flex,
            { color: mutedColor }]}>
            +{extra} more in details
          </Text>
          <Text style={[typography.body, { color: mutedColor }]}>
            ›
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 2 },
  eyebrow: {
    fontFamily: fonts.bold, fontSize: 11, letterSpacing: 1,
  },
  line: {
    flexDirection: 'row', alignItems: 'center', gap: 8,
    minHeight: 44,
  },
  flag: { color: colors.goldBright, fontSize: 12 },
  flagUrgent: { color: colors.danger },
  flex: { flex: 1 },
  pressed: { opacity: 0.75 },
});
