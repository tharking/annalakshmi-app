import React from 'react';
import { Pressable, Text, View } from 'react-native';
import type { Ionicons } from '@expo/vector-icons';
import type {
  Shift, SignupRowArea, SignupRowStatus,
} from '../api/types';
import { AppIcon, Card } from './ui';
import { colors, fonts, typography } from '../theme';

/** One standard Signup detail list (Kamal, Jan 1 2027 v2-v4):
 * the same 7 rows, same order, every Signup. Status is the
 * server row_status (only host + shelter required; an unset
 * optional area is green with the assumption stated). Glyph +
 * summary carry the reason, never colour alone. */
export const SIGNUP_ROWS: {
  area: SignupRowArea; title: string;
  icon: keyof typeof Ionicons.glyphMap;
}[] = [
  { area: 'people', title: 'People & roles', icon: 'people' },
  { area: 'shelters', title: 'Shelters', icon: 'home' },
  { area: 'menu_supplies', title: 'Menu & supplies', icon: 'list' },
  { area: 'cooking', title: 'Cooking', icon: 'restaurant' },
  { area: 'delivery', title: 'Delivery', icon: 'car' },
  { area: 'pics', title: 'Pics', icon: 'camera' },
  { area: 'wrap_up', title: 'Wrap up', icon: 'checkmark-circle' },
];

const GLYPH = {
  ok: { mark: '✓', color: colors.success, bg: colors.successTint,
    word: 'all set' },
  attention: { mark: '!', color: colors.warning,
    bg: colors.warningTint, word: 'needs attention' },
  blocking: { mark: '✕', color: colors.danger,
    bg: colors.dangerTint, word: 'blocking' },
  not_yet: { mark: '◷', color: colors.muted,
    bg: colors.purpleTint, word: 'not yet' },
} as const;

export function attentionCount(s: Shift): number {
  return SIGNUP_ROWS.filter(({ area }) => {
    const st = s.row_status?.[area]?.status;
    return st === 'attention' || st === 'blocking';
  }).length;
}

export function SignupRows({ s, onRow }: {
  s: Shift; onRow: (area: SignupRowArea) => void;
}) {
  return (
    <Card>
      {SIGNUP_ROWS.map(({ area, title, icon }, i) => {
        const row: SignupRowStatus = s.row_status?.[area]
          ?? { status: 'not_yet', summary: '' };
        const g = GLYPH[row.status] ?? GLYPH.not_yet;
        return (
          <Pressable key={area} accessibilityRole="button"
            accessibilityLabel={`${title}, ${g.word}`
              + `${row.summary ? `, ${row.summary}` : ''}`}
            onPress={() => onRow(area)}
            style={({ pressed }) => [{
              flexDirection: 'row', alignItems: 'center', gap: 12,
              minHeight: 56, paddingVertical: 8,
              borderTopWidth: i ? 1 : 0,
              borderTopColor: colors.hairline,
            }, pressed && { opacity: 0.75 }]}>
            <View style={{ width: 40, height: 40, borderRadius: 20,
              alignItems: 'center', justifyContent: 'center',
              backgroundColor: colors.purpleTint }}>
              <AppIcon name={icon} size={20} color={colors.purple} />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={{ fontFamily: fonts.semibold,
                color: colors.text, fontSize: 16 }}>{title}</Text>
              {row.summary ? (
                <Text style={typography.small}>{row.summary}</Text>
              ) : null}
            </View>
            <View style={{ width: 26, height: 26, borderRadius: 13,
              alignItems: 'center', justifyContent: 'center',
              backgroundColor: g.bg }}>
              <Text style={{ color: g.color,
                fontFamily: fonts.bold, fontSize: 14 }}>{g.mark}</Text>
            </View>
            <Text style={{ color: colors.muted, fontSize: 20 }}>›</Text>
          </Pressable>
        );
      })}
    </Card>
  );
}
