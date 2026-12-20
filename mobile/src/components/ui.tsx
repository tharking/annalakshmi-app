import React from 'react';
import {
  ActivityIndicator, Alert, Image, Pressable, ScrollView, StyleSheet, Switch,
  Text, TextInput, View, type TextInputProps,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { colors, radius, spacing, TAGLINE, typography } from '../theme';
import type { Shelter } from '../api/types';

export function Screen({ children, scroll = true }: { children: React.ReactNode; scroll?: boolean }) {
  const inner = <View style={styles.content}>{children}</View>;
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'left', 'right']}>
      {scroll ? <ScrollView contentContainerStyle={styles.scroll}>{inner}</ScrollView> : inner}
    </SafeAreaView>
  );
}

export function LogoHeader({ compact = false }: { compact?: boolean }) {
  return (
    <View style={styles.logoWrap}>
      <Image source={require('../../assets/annalakshmi-logo.png')}
        style={compact ? styles.logoSmall : styles.logo} resizeMode="contain"
        accessibilityLabel="Annalakshmi logo" />
      <Text style={styles.tagline}>{TAGLINE}</Text>
      <View style={styles.sewaRow}>
        <Image source={require('../../assets/sewa-seattle-logo.jpg')} style={styles.sewaLogo}
          resizeMode="contain" accessibilityLabel="Sewa Seattle logo" />
        <Text style={typography.small}>Sewa Seattle</Text>
      </View>
    </View>
  );
}

export function Button({ title, onPress, variant = 'primary', disabled, loading }: {
  title: string; onPress: () => void; variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
  disabled?: boolean; loading?: boolean;
}) {
  const busy = disabled || loading;
  return (
    <Pressable onPress={onPress} disabled={busy} accessibilityRole="button"
      style={({ pressed }) => [styles.button, styles[variant], pressed && styles.pressed, busy && styles.disabled]}>
      {loading ? <ActivityIndicator color={variant === 'primary' ? '#fff' : colors.purple} />
        : <Text style={[styles.buttonText, variant !== 'primary' && styles.buttonTextAlt,
            variant === 'danger' && { color: colors.danger }]}>{title}</Text>}
    </Pressable>
  );
}

export function TextField({ label, hint, ...props }: { label: string; hint?: string } & TextInputProps) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      <TextInput {...props} placeholderTextColor={colors.muted} style={styles.input} />
      {hint ? <Text style={typography.small}>{hint}</Text> : null}
    </View>
  );
}

export function Card({ children }: { children: React.ReactNode }) {
  return <View style={styles.card}>{children}</View>;
}
export function Chip({ label, selected, onPress }: { label: string; selected?: boolean; onPress?: () => void }) {
  return (
    <Pressable onPress={onPress} disabled={!onPress}
      style={[styles.chip, selected && styles.chipSelected]}>
      <Text style={[styles.chipText, selected && styles.chipTextSelected]}>{label}</Text>
    </Pressable>
  );
}

/** Shelter radio list. `offlineNote` shows when the fallback list is in use. */
export function ShelterPicker({ shelters, selectedId, onSelect, offlineNote }: {
  shelters: Shelter[]; selectedId?: Shelter['id'];
  onSelect: (s: Shelter) => void; offlineNote?: boolean;
}) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>Shelter</Text>
      {offlineNote ? <Text style={styles.warning}>
        Could not reach the server, so this is the starting shelter list. Your choice is confirmed when you are back online.
      </Text> : null}
      {shelters.map((s) => (
        <Pressable key={String(s.id)} onPress={() => onSelect(s)} accessibilityRole="radio"
          accessibilityState={{ selected: s.id === selectedId }}
          style={[styles.shelterRow, s.id === selectedId && styles.shelterSelected]}>
          <Text style={typography.body}>{s.name}</Text>
          {s.city ? <Text style={typography.small}>{s.city}</Text> : null}
        </Pressable>
      ))}
    </View>
  );
}

export function ToggleRow({ label, description, value, onChange }: {
  label: string; description?: string; value: boolean; onChange: (v: boolean) => void;
}) {
  return (
    <View style={styles.toggleRow}>
      <View style={styles.toggleText}>
        <Text style={typography.body}>{label}</Text>
        {description ? <Text style={typography.small}>{description}</Text> : null}
      </View>
      <Switch value={value} onValueChange={onChange} trackColor={{ true: colors.purple }} />
    </View>
  );
}

/** Explicit checkbox row (attestations, confirmations, selections).
 * The whole row is the tap target; state is announced as a checkbox. */
export function CheckboxRow({ label, description, value, onChange, disabled }: {
  label: string; description?: string; value: boolean;
  onChange: (v: boolean) => void; disabled?: boolean;
}) {
  return (
    <Pressable onPress={() => onChange(!value)} disabled={disabled}
      accessibilityRole="checkbox" accessibilityState={{ checked: value, disabled }}
      style={[styles.checkRow, disabled && styles.disabled]}>
      <View style={[styles.checkBox, value && styles.checkBoxChecked]}>
        {value ? <Text style={styles.checkMark}>✓</Text> : null}
      </View>
      <View style={styles.toggleText}>
        <Text style={typography.body}>{label}</Text>
        {description ? <Text style={typography.small}>{description}</Text> : null}
      </View>
    </Pressable>
  );
}

/** Shared loading / empty / error states so every screen behaves the same. */
export function Loading() { return <View style={styles.state}><ActivityIndicator color={colors.purple} size="large" /></View>; }
export function EmptyState({ title, message }: { title: string; message?: string }) {
  return <Card><Text style={typography.heading}>{title}</Text>
    {message ? <Text style={typography.small}>{message}</Text> : null}</Card>;
}
export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Card>
      <Text style={[typography.heading, { color: colors.danger }]}>Something went wrong</Text>
      <Text style={typography.body}>{message}</Text>
      {onRetry ? <Button title="Try again" variant="secondary" onPress={onRetry} /> : null}
    </Card>
  );
}
/** Confirm dialog for destructive / public actions. Resolves true only
 * when the user explicitly confirms. */
export function confirmAction(
  title: string, message: string, confirmLabel = 'Confirm',
): Promise<boolean> {
  return new Promise((resolve) => {
    Alert.alert(title, message, [
      { text: 'Cancel', style: 'cancel', onPress: () => resolve(false) },
      { text: confirmLabel, style: 'destructive', onPress: () => resolve(true) },
    ], { cancelable: true, onDismiss: () => resolve(false) });
  });
}

export function Notice({ message, tone = 'info' }: { message: string; tone?: 'info' | 'success' | 'error' }) {
  return <Text style={[styles.notice, tone === 'success' && { color: colors.success },
    tone === 'error' && { color: colors.danger }]}>{message}</Text>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  scroll: { flexGrow: 1 },
  content: { padding: spacing.md, gap: spacing.md },
  logoWrap: { alignItems: 'center', gap: spacing.xs, paddingVertical: spacing.md },
  logo: { width: 180, height: 180 }, logoSmall: { width: 96, height: 96 },
  tagline: { fontSize: 17, fontWeight: '600', color: colors.maroon, fontStyle: 'italic' },
  sewaRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  sewaLogo: { width: 36, height: 36, borderRadius: 18 },
  button: { borderRadius: radius.md, paddingVertical: 14, paddingHorizontal: spacing.md, alignItems: 'center' },
  primary: { backgroundColor: colors.purple },
  secondary: { backgroundColor: colors.goldLight },
  danger: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.danger },
  ghost: { backgroundColor: 'transparent' },
  pressed: { opacity: 0.8 }, disabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  buttonTextAlt: { color: colors.purple },
  field: { gap: spacing.sm },
  label: { fontSize: 15, fontWeight: '600', color: colors.purple },
  input: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border,
    borderRadius: radius.md, paddingHorizontal: spacing.md, paddingVertical: 12, fontSize: 16, color: colors.text },
  card: { backgroundColor: colors.surface, borderRadius: radius.lg, padding: spacing.md,
    gap: spacing.sm, borderWidth: 1, borderColor: colors.border },
  chip: { borderWidth: 1, borderColor: colors.gold, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 6, alignSelf: 'flex-start' },
  chipSelected: { backgroundColor: colors.purple, borderColor: colors.purple },
  chipText: { color: colors.purple, fontWeight: '600' }, chipTextSelected: { color: '#fff' },
  shelterRow: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border,
    borderRadius: radius.md, padding: spacing.md },
  shelterSelected: { borderColor: colors.purple, borderWidth: 2, backgroundColor: '#F3EAFB' },
  warning: { color: colors.warning, fontSize: 14 },
  toggleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.sm },
  toggleText: { flex: 1, gap: 2 },
  checkRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md, paddingVertical: spacing.sm },
  checkBox: { width: 26, height: 26, borderRadius: 6, borderWidth: 2,
    borderColor: colors.purple, alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.surface, marginTop: 2 },
  checkBoxChecked: { backgroundColor: colors.purple },
  checkMark: { color: '#fff', fontSize: 16, fontWeight: '700', lineHeight: 18 },
  state: { padding: spacing.xl, alignItems: 'center' },
  notice: { fontSize: 15, color: colors.purple },
});
