import React from 'react';
import { Pressable, Text, View, type TextStyle } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { Id } from '../api/types';
import type {
  FamilySection, MainStackParamList, ShelterSection,
} from '../navigation/types';
import { colors, typography } from '../theme';
import { displayName } from '../utils/displayName';
import { FamilyAvatar } from './ProfilePicture';

type Nav = NativeStackNavigationProp<MainStackParamList>;

/**
 * One tappable family everywhere (Kamal, Dec 28 2026): picture
 * bubble + name open the one Family details landing. Without a
 * family id it renders plain (never a dead tap). Nested inside a
 * card Pressable it still wins its own tap target.
 */
export function FamilyLink({ familyId, name, avatarUrl, size = 36,
  subtitle, section, showAvatar = true, textStyle, programSlug }: {
  familyId?: Id | null;
  name?: string | null;
  avatarUrl?: string | null;
  size?: number;
  subtitle?: string;
  section?: FamilySection;
  showAvatar?: boolean;
  textStyle?: TextStyle;
  programSlug?: string;
}) {
  const navigation = useNavigation<Nav>();
  const label = displayName(name ?? '', 'Volunteer family');
  const content = (
    <>
      {showAvatar ? (
        <FamilyAvatar name={label} avatarUrl={avatarUrl} size={size} />
      ) : null}
      <View style={{ flexShrink: 1, minWidth: 0 }}>
        <Text style={textStyle ?? typography.bodyStrong}>{label}</Text>
        {subtitle ? (
          <Text style={typography.small}>{subtitle}</Text>
        ) : null}
      </View>
    </>
  );
  if (!familyId) {
    return (
      <View style={{ flexDirection: 'row', alignItems: 'center',
        gap: 10, flexShrink: 1 }}>{content}</View>
    );
  }
  return (
    <Pressable accessibilityRole="button"
      accessibilityLabel={`Open ${label} family details`}
      hitSlop={6}
      onPress={() => navigation.navigate('FamilyDetail', {
        familyId, ...(section ? { section } : {}),
        ...(programSlug ? { programSlug } : {}),
      })}
      style={({ pressed }) => [{
        flexDirection: 'row', alignItems: 'center', gap: 10,
        flexShrink: 1, minHeight: 44,
      }, pressed && { opacity: 0.75 }]}>
      {content}
      <Text accessibilityElementsHidden
        importantForAccessibility="no"
        style={{ color: colors.purple, fontSize: 18 }}>›</Text>
    </Pressable>
  );
}

/** One tappable shelter name everywhere: opens the one Shelter
 * details landing. Plain text without a shelter id. */
export function ShelterLink({ shelterId, name, subtitle, section,
  textStyle }: {
  shelterId?: Id | null;
  name?: string | null;
  subtitle?: string;
  section?: ShelterSection;
  textStyle?: TextStyle;
}) {
  const navigation = useNavigation<Nav>();
  const label = (name ?? '').trim() || 'Shelter';
  if (!shelterId) {
    return (
      <View style={{ flexShrink: 1 }}>
        <Text style={textStyle ?? typography.bodyStrong}>{label}</Text>
        {subtitle ? (
          <Text style={typography.small}>{subtitle}</Text>
        ) : null}
      </View>
    );
  }
  return (
    <Pressable accessibilityRole="button"
      accessibilityLabel={`Open ${label} shelter details`}
      hitSlop={6}
      onPress={() => navigation.navigate('ShelterDetail', {
        shelterId, ...(section ? { section } : {}),
      })}
      style={({ pressed }) => [{
        flexDirection: 'row', alignItems: 'center', gap: 6,
        flexShrink: 1, minHeight: 44,
      }, pressed && { opacity: 0.75 }]}>
      <View style={{ flexShrink: 1, minWidth: 0 }}>
        <Text style={textStyle ?? typography.bodyStrong}>{label}</Text>
        {subtitle ? (
          <Text style={typography.small}>{subtitle}</Text>
        ) : null}
      </View>
      <Text accessibilityElementsHidden
        importantForAccessibility="no"
        style={{ color: colors.purple, fontSize: 18 }}>›</Text>
    </Pressable>
  );
}
