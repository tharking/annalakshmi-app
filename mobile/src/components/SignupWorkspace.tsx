import React from 'react';
import { Pressable, Text, View } from 'react-native';
import type { Shift } from '../api/types';
import { Card, Chip } from './ui';
import { ActionItemsList } from './ActionItems';
import { colors, fonts, typography } from '../theme';

/** One Signup workspace (Kamal, Jan 1 2027): same timeline,
 * checklist and four sections for host, contributor, delivery,
 * organizer and browsing volunteers. Controls inside each section
 * are role-scoped; the representation never changes by surface. */
export function workspaceSteps(s: Shift) {
  const supplies = s.supplies_checklist ?? [];
  const claimed = supplies.filter((l) => (l.claims ?? [])
    .some((c) => c.status === 'claimed' || c.status === 'brought')).length;
  return [
    { key: 'team', label: 'Team',
      state: s.cook_family && s.delivery_family ? 'done' : 'attention',
      detail: s.cook_family ? 'Host set' : 'Host needed' },
    { key: 'menu', label: 'Menu',
      state: s.menu_names?.length || s.menu_mode === 'outside_app'
        ? 'done' : 'attention',
      detail: s.menu_names?.join(', ')
        ?? (s.menu_mode === 'outside_app'
          ? 'Handled outside the app' : 'Not chosen yet') },
    { key: 'supplies', label: 'Supplies',
      state: !supplies.length || claimed >= supplies.length
        ? 'done' : 'attention',
      detail: supplies.length
        ? `${claimed} of ${supplies.length} claimed` : 'No list yet' },
    { key: 'delivery', label: 'Delivery',
      state: s.delivery_family ? 'done' : 'attention',
      detail: s.delivery_family ? 'Delivery set' : 'Delivery needed' },
    { key: 'pics', label: 'Pics',
      state: (s.consented_photo_count ?? s.photo_count ?? 0) > 0
        ? 'done' : 'todo',
      detail: (s.consented_photo_count ?? s.photo_count ?? 0) > 0
        ? `${s.consented_photo_count ?? s.photo_count} shared`
        : 'After service' },
  ] as const;
}

export function SignupWorkspace({ s, roleLabel, onSection }: {
  s: Shift;
  roleLabel: string;
  onSection: (section: 'plan' | 'team' | 'delivery' | 'wrap') => void;
}) {
  const steps = workspaceSteps(s);
  const sections = [
    ['plan', 'Plan', 'Menu, supplies, payment, cooking & pickup'],
    ['team', 'Team', 'Host, contributors, delivery, invites'],
    ['delivery', 'Delivery', 'Pickup, drop-offs, handed over'],
    ['wrap', 'Wrap up', 'Pics, volunteers, complete, thank-you'],
  ] as const;
  return (
    <Card>
      <Text style={typography.heading}>Signup workspace</Text>
      <Text style={typography.small}>
        {roleLabel} · shelters and meals above · one plan for
        everyone on this Signup
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
        {steps.map((step) => (
          <Chip key={step.key}
            label={`${step.state === 'done' ? '✓'
              : step.state === 'attention' ? '!' : '○'} ${step.label}`} />
        ))}
      </View>
      {steps.map((step) => (
        <Text key={step.key} style={typography.small}>
          {step.label}: {step.detail}
        </Text>
      ))}
      <ActionItemsList items={s.action_items}
        shiftId={s.primary_shift_id ?? s.id} max={6} />
      {sections.map(([key, title, subtitle]) => (
        <Pressable key={key} accessibilityRole="button"
          accessibilityLabel={title}
          onPress={() => onSection(key)}
          style={({ pressed }) => ({
            paddingVertical: 10,
            borderTopWidth: 1, borderTopColor: colors.border,
            opacity: pressed ? 0.6 : 1,
          })}>
          <Text style={{ fontFamily: fonts.semibold,
            color: colors.text }}>{title} ›</Text>
          <Text style={typography.small}>{subtitle}</Text>
        </Pressable>
      ))}
    </Card>
  );
}
