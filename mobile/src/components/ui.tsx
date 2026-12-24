import React, { useState } from 'react';
import {
  ActivityIndicator, Image, Modal, Platform, Pressable, ScrollView, StyleSheet, Switch,
  Text, TextInput, View, type TextInputProps,
} from 'react-native';
import { NavigationContext } from '@react-navigation/native';
import { Ionicons } from '@expo/vector-icons';
import { SafeAreaView } from 'react-native-safe-area-context';
import { colors, radius, spacing, typography } from '../theme';
import type { Menu, Shelter } from '../api/types';

export function Screen({ children, scroll = true, footer }: {
  children: React.ReactNode; scroll?: boolean;
  /** Sticky bar pinned under the scroll area (assign/save bars). */
  footer?: React.ReactNode;
}) {
  const inner = <View style={styles.content}>{children}</View>;
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'left', 'right']}>
      {scroll ? <ScrollView contentContainerStyle={styles.scroll}>{inner}</ScrollView> : inner}
      {footer ? <View style={styles.footer}>{footer}</View> : null}
      {/* Global confirm host: confirmAction() renders here, on every
          platform. Alert.alert is a silent no-op on web (audit P0-1). */}
      <ConfirmHost />
    </SafeAreaView>
  );
}

/**
 * Branding, once. The logo already carries the name and tagline, so no
 * tagline text is repeated under it; Sewa Seattle stays as one small
 * row. Compact is the default so the first screen is content, not
 * branding (audit §4).
 */
export function LogoHeader({ compact = true }: { compact?: boolean }) {
  return (
    <View style={[styles.logoWrap, compact && styles.logoWrapCompact]}>
      <Image source={require('../../assets/annalakshmi-logo.png')}
        style={compact ? styles.logoSmall : styles.logo} resizeMode="contain"
        accessibilityLabel="Annalakshmi logo" />
      <View style={styles.sewaRow} accessibilityLabel="Annalakshmi by Sewa Seattle">
        <Text style={styles.byline}>by</Text>
        <Image source={require('../../assets/sewa-seattle-logo.jpg')} style={styles.sewaLogo}
          resizeMode="contain" accessibilityLabel="Sewa Seattle logo" />
        <Text style={styles.bylineStrong}>Sewa Seattle</Text>
      </View>
    </View>
  );
}

/** Ionicons font does not load in the web bundle (empty circles in
 * E2E screenshots); web falls back to a plain symbol glyph. */
const WEB_SYMBOLS: Record<string, string> = {
  calendar: '▦', people: '👥', heart: '♥', settings: '⚙', home: '⌂',
  grid: '▦', 'person-circle': '◉', 'cloud-upload': '⬆',
  'logo-whatsapp': '✆', copy: '⧉', link: '🔗', 'people-circle': '👥',
  'add-circle': '+', options: '⚙', 'share-social': '↗', restaurant: '🍽', flask: '🧪',
  refresh: '↻', camera: '📷', checkmark: '✓',
};
export function AppIcon({ name, size = 24, color }: {
  name: keyof typeof Ionicons.glyphMap; size?: number; color: string;
}) {
  if (Platform.OS === 'web') {
    return <Text accessibilityElementsHidden importantForAccessibility="no-hide-descendants"
      style={{ fontSize: size - 4, color, lineHeight: size }}>
      {WEB_SYMBOLS[name] ?? '•'}</Text>;
  }
  return <Ionicons name={name} size={size} color={color} />;
}

export function Button({ title, onPress, variant = 'primary', disabled, loading, icon }: {
  title: string; onPress: () => void; variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
  disabled?: boolean; loading?: boolean; icon?: keyof typeof Ionicons.glyphMap;
}) {
  const busy = disabled || loading;
  return (
    <Pressable onPress={onPress} disabled={busy} accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ disabled: Boolean(busy), busy: Boolean(loading) }}
      style={({ pressed }) => [styles.button, styles[variant], pressed && styles.pressed, busy && styles.disabled]}>
      {loading ? <ActivityIndicator color={variant === 'danger' ? colors.danger : colors.purple} />
        : <View style={styles.buttonInner}>
            {icon ? <AppIcon name={icon} size={20}
              color={variant === 'danger' ? colors.danger : colors.purple} /> : null}
            <Text style={[styles.buttonText,
              variant !== 'primary' && styles.buttonTextLink,
              variant === 'danger' && { color: colors.danger }]}>{title}</Text>
          </View>}
    </Pressable>
  );
}

/** Secondary action: a plain text link. Screens get ONE primary
 * (gold) Button; everything else is a TextLink (or Button
 * variant secondary/ghost/danger, which render the same way). */
export function TextLink({ title, onPress, disabled, danger }: {
  title: string; onPress: () => void; disabled?: boolean; danger?: boolean;
}) {
  return <Button title={title} variant={danger ? 'danger' : 'ghost'}
    disabled={disabled} onPress={onPress} />;
}

/** One row of filter chips (state / role / section filters). */
export function FilterRow<T extends string>({ options, value, onChange }: {
  options: [T, string][]; value: T; onChange: (v: T) => void;
}) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {options.map(([key, label]) => (
        <Chip key={key} label={label} selected={value === key}
          onPress={() => onChange(key)} />
      ))}
    </View>
  );
}

export function TextField({ label, hint, ...props }: { label?: string; hint?: string } & TextInputProps) {
  return (
    <View style={styles.field}>
      {label ? <Text style={styles.label}>{label}</Text> : null}
      <TextInput {...props} accessibilityLabel={props.accessibilityLabel ?? label}
        placeholderTextColor={colors.muted} style={styles.input} />
      {hint ? <Text style={typography.small}>{hint}</Text> : null}
    </View>
  );
}

export function Card({ children }: { children: React.ReactNode }) {
  return <View style={styles.card}>{children}</View>;
}

export function Chip({ label, selected, onPress }: { label: string; selected?: boolean; onPress?: () => void }) {
  if (!onPress) {
    return (
      <View accessibilityRole="text" accessibilityLabel={label}
        style={[styles.chip, selected && styles.chipSelected]}>
        <Text style={[styles.chipText, selected && styles.chipTextSelected]}>{label}</Text>
      </View>
    );
  }
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label}
      accessibilityState={{ selected: Boolean(selected) }} hitSlop={4}
      style={({ pressed }) => [styles.chip, selected && styles.chipSelected, pressed && styles.pressed]}>
      <Text style={[styles.chipText, selected && styles.chipTextSelected]}>{label}</Text>
    </Pressable>
  );
}

/** Shared recipe detail: ingredients/supplies per batch, scaling to
 * the Sunday's meals, prep steps/time. Expandable in menu + invite. */
export function RecipeDetails({ item, meals }: { item: Menu; meals?: number | null }) {
  const [open, setOpen] = React.useState(false);
  const batches = meals && item.serves ? Math.ceil(meals / item.serves) : null;
  const hasRecipe = Boolean(item.ingredients || item.supplies
    || item.prep_steps || item.recipe_notes || item.prep_time_minutes);
  return (
    <View>
      <Text style={typography.small}>
        {item.category ? item.category.replace(/^./, (c) => c.toUpperCase()) : ''}
        {item.serves ? ` · serves about ${item.serves} each time you make it` : ''}
        {batches ? ` · make it ${batches} ${batches === 1 ? 'time' : 'times'} for ${meals} meals` : ''}
        {item.prep_time_minutes ? ` · prep about ${item.prep_time_minutes} min` : ''}
      </Text>
      {item.description ? <Text style={typography.body}>{item.description}</Text> : null}
      {hasRecipe ? (
        <Button title={open ? 'Hide recipe' : 'View recipe'} variant="ghost"
          onPress={() => setOpen(!open)} />
      ) : null}
      {open ? (
        <View>
          {item.ingredients ? (
            <Text style={typography.body}>
              {`Ingredients${batches && batches > 1 ? ` (multiply by ${batches})` : ''}:\n${item.ingredients}`}
            </Text>) : null}
          {item.supplies ? (
            <Text style={typography.body}>{`Supplies:\n${item.supplies}`}</Text>) : null}
          {item.prep_steps ? (
            <Text style={typography.body}>{`Prep steps:\n${item.prep_steps}`}</Text>) : null}
          {item.recipe_notes ? <Text style={typography.small}>{item.recipe_notes}</Text> : null}
          {item.allergens ? <Text style={typography.small}>Allergens: {item.allergens}</Text> : null}
        </View>
      ) : null}
    </View>
  );
}

/**
 * Hub list row (Manage hub, audit §4/§7): one row per destination with
 * a waiting-count badge and a chevron, instead of equal-weight buttons.
 * The badge only shows when there is work waiting (count > 0).
 */
export function ListRow({ title, subtitle, badgeCount, badgeLabel, onPress, disabled, icon, avatarName }: {
  title: string; subtitle?: string;
  badgeCount?: number; badgeLabel?: string;
  onPress?: () => void; disabled?: boolean;
  icon?: keyof typeof Ionicons.glyphMap; avatarName?: string;
}) {
  const showBadge = badgeCount !== undefined && badgeCount > 0;
  const label = [title, subtitle,
    showBadge ? (badgeLabel ?? `${badgeCount} waiting`) : null,
  ].filter(Boolean).join('. ');
  return (
    <Pressable onPress={onPress} disabled={disabled || !onPress}
      accessibilityRole={onPress ? 'button' : 'text'} accessibilityLabel={label}
      accessibilityState={{ disabled: Boolean(disabled) }}
      style={({ pressed }) => [styles.listRow, pressed && styles.pressed, disabled && styles.disabled]}>
      {avatarName ? <Avatar name={avatarName} /> : icon ? (
        <View style={styles.listRowIcon}>
          <AppIcon name={icon} size={24} color={colors.purple} />
        </View>) : null}
      <View style={styles.listRowText}>
        <Text style={styles.listRowTitle}>{title}</Text>
        {subtitle ? <Text style={typography.small}>{subtitle}</Text> : null}
      </View>
      {showBadge ? (
        <View style={styles.badge}>
          <Text style={styles.badgeText}>{badgeCount > 99 ? '99+' : badgeCount}</Text>
        </View>
      ) : null}
      {onPress ? <Text style={styles.chevron} accessibilityElementsHidden importantForAccessibility="no">›</Text> : null}
    </Pressable>
  );
}

export function Avatar({ name, size = 44 }: { name: string; size?: number }) {
  const clean = name.replace(/^~/, '').trim();
  const initials = clean.split(/\s+/).filter(Boolean).slice(0, 2)
    .map((w) => w[0]?.toUpperCase()).join('') || '?';
  return (
    <View accessibilityElementsHidden importantForAccessibility="no"
      style={[styles.avatar, { width: size, height: size, borderRadius: size / 2 }]}>
      <Text style={styles.avatarText}>{initials}</Text>
    </View>
  );
}

export function IconLabel({ icon, label }: {
  icon: keyof typeof Ionicons.glyphMap; label: string;
}) {
  return (
    <View style={styles.iconLabel} accessibilityRole="text" accessibilityLabel={label}>
      <AppIcon name={icon} size={18} color={colors.purple} />
      <Text style={typography.small}>{label}</Text>
    </View>
  );
}

/** Shelter radio list, minimal: search + first five, show-all on
 * demand, so signup is not a wall of shelters before the form.
 * The selected shelter always stays visible. */
export function ShelterPicker({ shelters, selectedId, onSelect, offlineNote }: {
  shelters: Shelter[]; selectedId?: Shelter['id'];
  onSelect: (s: Shelter) => void; offlineNote?: boolean;
}) {
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  const q = query.trim().toLowerCase();
  const matches = shelters.filter((s) => !q
    || s.name.toLowerCase().includes(q)
    || (s.city ?? '').toLowerCase().includes(q));
  const visible = showAll || q ? matches : matches.slice(0, 5);
  const selected = shelters.find((s) => s.id === selectedId);
  const rows = selected && !visible.some((s) => s.id === selected.id)
    ? [selected, ...visible] : visible;
  return (
    <View style={styles.field}>
      <Text style={styles.label}>Shelter</Text>
      {offlineNote ? <Text style={styles.warning}>
        Could not reach the server, so this is the starting shelter list. Your choice is confirmed when you are back online.
      </Text> : null}
      {shelters.length > 5 ? (
        <TextInput value={query} onChangeText={setQuery}
          placeholder="Search shelters by name or city"
          accessibilityLabel="Search shelters"
          placeholderTextColor={colors.muted} style={styles.input} />
      ) : null}
      {rows.map((s) => (
        <Pressable key={String(s.id)} onPress={() => onSelect(s)} accessibilityRole="radio"
          accessibilityLabel={s.city ? `${s.name}, ${s.city}` : s.name}
          accessibilityState={{ selected: s.id === selectedId }}
          style={[styles.shelterRow, s.id === selectedId && styles.shelterSelected]}>
          <Text style={typography.body}>{s.name}</Text>
          {s.city ? <Text style={typography.small}>{s.city}</Text> : null}
        </Pressable>
      ))}
      {matches.length === 0 ? (
        <Text style={typography.small}>
          {q ? 'No shelter matches that search. Try another name or city.'
            : 'No shelters to pick yet. An organizer adds shelters here; '
              + 'you can finish signing up and pick one later.'}
        </Text>
      ) : null}
      {!showAll && !q && matches.length > 5 ? (
        <TextLink title={`Show all ${matches.length} shelters`}
          onPress={() => setShowAll(true)} />
      ) : null}
      {showAll && matches.length > 5 ? (
        <TextLink title="Show fewer shelters"
          onPress={() => setShowAll(false)} />
      ) : null}
    </View>
  );
}
/** Whole row is the tap target; announced as one switch. */
export function ToggleRow({ label, description, value, onChange, disabled }: {
  label: string; description?: string; value: boolean;
  onChange: (v: boolean) => void; disabled?: boolean;
}) {
  return (
    <Pressable onPress={() => onChange(!value)} disabled={disabled}
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityHint={description}
      accessibilityState={{ checked: value }}
      style={({ pressed }) => [styles.toggleRow, pressed && styles.pressed]}>
      <View style={styles.toggleText}>
        <Text style={typography.body}>{label}</Text>
        {description ? <Text style={typography.small}>{description}</Text> : null}
      </View>
      {/* Display only: the row handles the tap, so a tap on the switch
          itself cannot toggle twice. */}
      <View pointerEvents="none" accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        <Switch value={value} onValueChange={onChange} accessible={false}
          trackColor={{ true: colors.purple }} />
      </View>
    </Pressable>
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
      accessibilityRole="checkbox" accessibilityLabel={label}
      accessibilityHint={description}
      accessibilityState={{ checked: value, disabled }}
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
/** Empty state always names the next action: pass actionTitle +
 * onAction for the one gold next step (or a message that says
 * exactly what to do next when the action is already on screen). */
export function EmptyState({ title, message, actionTitle, onAction }: {
  title: string; message?: string;
  actionTitle?: string; onAction?: () => void;
}) {
  return <Card><Text style={typography.heading}>{title}</Text>
    {message ? <Text style={typography.small}>{message}</Text> : null}
    {actionTitle && onAction
      ? <Button title={actionTitle} onPress={onAction} /> : null}</Card>;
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

/* ------------------------------------------------------------------ */
/* Cross-platform confirm (audit P0-1)                                 */
/*                                                                     */
/* Alert.alert is unsupported in react-native-web, so every confirm   */
/* was a silent no-op on web. confirmAction() now enqueues a request  */
/* and the ConfirmHost rendered inside Screen shows it as a modal.    */
/* Requests queue, so back-to-back confirms resolve in order.         */
/* ------------------------------------------------------------------ */

interface ConfirmRequest {
  id: number;
  title: string;
  message: string;
  confirmLabel: string;
  cancelLabel: string;
  destructive: boolean;
  resolve: (ok: boolean) => void;
}

let nextConfirmId = 1;
const confirmQueue: ConfirmRequest[] = [];
/** Mounted hosts, most recently focused last; only the last renders. */
const confirmHosts: symbol[] = [];
const confirmListeners = new Set<() => void>();

function emitConfirm() {
  confirmListeners.forEach((listener) => listener());
}

const DESTRUCTIVE_LABEL = /delete|remove|disconnect|revoke|discard|leave/i;

/** Confirm dialog for destructive / public actions. Resolves true only
 * when the user explicitly confirms; cancel, backdrop tap, Escape and
 * the Android back button all resolve false. */
export function confirmAction(
  title: string, message: string, confirmLabel = 'Confirm',
  options?: { cancelLabel?: string; destructive?: boolean },
): Promise<boolean> {
  return new Promise((resolve) => {
    confirmQueue.push({
      id: nextConfirmId++,
      title,
      message,
      confirmLabel,
      cancelLabel: options?.cancelLabel ?? 'Cancel',
      destructive: options?.destructive ?? DESTRUCTIVE_LABEL.test(confirmLabel),
      resolve,
    });
    emitConfirm();
  });
}

function settleConfirm(request: ConfirmRequest, ok: boolean) {
  const index = confirmQueue.indexOf(request);
  if (index >= 0) confirmQueue.splice(index, 1);
  emitConfirm();
  request.resolve(ok);
}

function ConfirmHost() {
  const [, setTick] = React.useState(0);
  const hostId = React.useRef<symbol>();
  if (!hostId.current) hostId.current = Symbol('confirm-host');
  const navigation = React.useContext(NavigationContext);

  React.useEffect(() => {
    const id = hostId.current as symbol;
    const listener = () => setTick((t) => t + 1);
    const bringToFront = () => {
      const index = confirmHosts.indexOf(id);
      if (index >= 0) confirmHosts.splice(index, 1);
      confirmHosts.push(id);
      emitConfirm();
    };
    confirmHosts.push(id);
    confirmListeners.add(listener);
    // A screen that regains focus (tab switch, going back) becomes the
    // host, so the modal never renders inside a hidden screen.
    const unsubscribe = navigation?.addListener?.('focus', bringToFront);
    if (navigation?.isFocused?.()) bringToFront();
    emitConfirm();
    return () => {
      confirmListeners.delete(listener);
      const index = confirmHosts.indexOf(id);
      if (index >= 0) confirmHosts.splice(index, 1);
      unsubscribe?.();
      emitConfirm();
    };
  }, [navigation]);

  const request = confirmQueue[0];
  const isActiveHost = confirmHosts[confirmHosts.length - 1] === hostId.current;
  if (!request || !isActiveHost) return null;

  const cancel = () => settleConfirm(request, false);
  const confirm = () => settleConfirm(request, true);
  return (
    <Modal visible transparent animationType="fade" onRequestClose={cancel}>
      <View style={styles.confirmBackdrop}>
        <Pressable style={styles.confirmBackdropTap} onPress={cancel}
          accessibilityRole="button" accessibilityLabel={request.cancelLabel} />
        <View style={styles.confirmCard} accessibilityViewIsModal
          importantForAccessibility="yes" accessibilityRole="alert"
          accessibilityLabel={`${request.title}. ${request.message}`}>
          <Text style={styles.confirmTitle}>{request.title}</Text>
          <Text style={styles.confirmMessage}>{request.message}</Text>
          <View style={styles.confirmButtons}>
            <Pressable onPress={cancel} accessibilityRole="button"
              accessibilityLabel={request.cancelLabel}
              style={({ pressed }) => [styles.confirmButton, styles.confirmCancel, pressed && styles.pressed]}>
              <Text style={styles.confirmCancelText}>{request.cancelLabel}</Text>
            </Pressable>
            <Pressable onPress={confirm} accessibilityRole="button"
              accessibilityLabel={request.confirmLabel}
              style={({ pressed }) => [styles.confirmButton,
                request.destructive ? styles.confirmDanger : styles.confirmPrimary,
                pressed && styles.pressed]}>
              <Text style={styles.confirmPrimaryText}>{request.confirmLabel}</Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  );
}

/** Visible save/error feedback: a tinted, bordered box, announced to
 * screen readers, instead of bare text that is easy to miss. */
export function Notice({ message, tone = 'info' }: { message: string; tone?: 'info' | 'success' | 'error' }) {
  return (
    <View accessibilityRole={tone === 'error' ? 'alert' : 'text'}
      accessibilityLiveRegion={tone === 'error' ? 'assertive' : 'polite'}
      style={[styles.noticeBox, styles[`notice_${tone}`]]}>
      <Text style={[styles.notice, tone === 'success' && { color: colors.success },
        tone === 'error' && { color: colors.danger }]}>{message}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.cream },
  scroll: { flexGrow: 1 },
  footer: { width: '100%', maxWidth: 720, alignSelf: 'center', borderTopWidth: 1, borderTopColor: colors.border,
    backgroundColor: colors.surface, padding: spacing.md,
    gap: spacing.sm },
  content: { padding: spacing.md, gap: spacing.md, width: '100%', maxWidth: 720, alignSelf: 'center' },
  logoWrap: { alignItems: 'center', gap: spacing.xs, paddingVertical: spacing.md },
  logoWrapCompact: { paddingVertical: spacing.sm },
  logo: { width: 150, height: 150 }, logoSmall: { width: 88, height: 88 },
  sewaRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  sewaLogo: { width: 28, height: 28, borderRadius: 0 },
  byline: { ...typography.small, color: colors.muted },
  bylineStrong: { ...typography.small, fontWeight: '700', color: colors.purple },
  sewaText: { fontSize: 13, color: colors.muted },
  button: { borderRadius: radius.md, minHeight: 48, paddingVertical: 14, paddingHorizontal: spacing.md, alignItems: 'center', justifyContent: 'center' },
  // The one primary action per screen is gold; purple text on
  // goldLight passes AA. Secondary/danger/ghost are text links.
  primary: { backgroundColor: colors.goldLight, borderWidth: 1, borderColor: colors.gold },
  secondary: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10, paddingHorizontal: 4, alignItems: 'flex-start' },
  danger: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10, paddingHorizontal: 4, alignItems: 'flex-start' },
  ghost: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10, paddingHorizontal: 4, alignItems: 'flex-start' },
  pressed: { opacity: 0.8 }, disabled: { opacity: 0.5 },
  buttonInner: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  buttonText: { color: colors.purple, fontSize: 16, fontWeight: '700' },
  buttonTextLink: { color: colors.purple, fontWeight: '600', textDecorationLine: 'underline' },
  field: { gap: spacing.sm },
  label: { fontSize: 15, fontWeight: '600', color: colors.purple },
  input: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border,
    borderRadius: radius.md, paddingHorizontal: spacing.md, paddingVertical: 12, fontSize: 16, color: colors.text },
  card: { backgroundColor: colors.surface, borderRadius: radius.lg, padding: spacing.md,
    gap: spacing.sm, borderWidth: 1, borderColor: colors.border },
  chip: { borderWidth: 1, borderColor: colors.gold, borderRadius: 999,
    minHeight: 44, paddingHorizontal: 14, paddingVertical: 8,
    alignSelf: 'flex-start', alignItems: 'center', justifyContent: 'center' },
  chipSelected: { backgroundColor: colors.purple, borderColor: colors.purple },
  chipText: { color: colors.purple, fontWeight: '600' }, chipTextSelected: { color: '#fff' },
  listRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md,
    minHeight: 60, backgroundColor: colors.surface, borderWidth: 1,
    borderColor: colors.border, borderRadius: radius.md,
    paddingHorizontal: spacing.md, paddingVertical: spacing.sm },
  listRowText: { flex: 1, gap: 2 },
  listRowIcon: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#F3EAFB',
    alignItems: 'center', justifyContent: 'center' },
  avatar: { backgroundColor: colors.purple, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  iconLabel: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  listRowTitle: { fontSize: 16, fontWeight: '600', color: colors.text },
  badge: { minWidth: 28, height: 28, borderRadius: 14, paddingHorizontal: 8,
    backgroundColor: colors.maroon, alignItems: 'center', justifyContent: 'center' },
  badgeText: { color: '#fff', fontSize: 14, fontWeight: '700' },
  chevron: { fontSize: 24, color: colors.muted },
  shelterRow: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border,
    borderRadius: radius.md, padding: spacing.md, minHeight: 48, justifyContent: 'center' },
  shelterSelected: { borderColor: colors.purple, borderWidth: 2, backgroundColor: '#F3EAFB' },
  warning: { color: colors.warning, fontSize: 14 },
  toggleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, paddingVertical: spacing.sm, minHeight: 48 },
  toggleText: { flex: 1, gap: 2 },
  checkRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md, paddingVertical: spacing.sm, minHeight: 48 },
  checkBox: { width: 26, height: 26, borderRadius: 6, borderWidth: 2,
    borderColor: colors.purple, alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.surface, marginTop: 2 },
  checkBoxChecked: { backgroundColor: colors.purple },
  checkMark: { color: '#fff', fontSize: 16, fontWeight: '700', lineHeight: 18 },
  state: { padding: spacing.xl, alignItems: 'center' },
  noticeBox: { borderWidth: 1, borderRadius: radius.md, padding: spacing.md },
  notice_info: { backgroundColor: '#F3EAFB', borderColor: colors.purpleLight },
  notice_success: { backgroundColor: '#E6F4EA', borderColor: colors.success },
  notice_error: { backgroundColor: '#FDECEA', borderColor: colors.danger },
  notice: { fontSize: 15, lineHeight: 21, color: colors.purple },
  confirmBackdrop: { flex: 1, backgroundColor: 'rgba(42, 24, 54, 0.55)',
    alignItems: 'center', justifyContent: 'center', padding: spacing.lg },
  confirmBackdropTap: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  confirmCard: { width: '100%', maxWidth: 420, backgroundColor: colors.surface,
    borderRadius: radius.lg, padding: spacing.lg, gap: spacing.md },
  confirmTitle: { fontSize: 19, lineHeight: 25, fontWeight: '700', color: colors.purple },
  confirmMessage: { fontSize: 16, lineHeight: 23, color: colors.text },
  confirmButtons: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.xs },
  confirmButton: { flex: 1, minHeight: 48, borderRadius: radius.md,
    alignItems: 'center', justifyContent: 'center', paddingHorizontal: spacing.md },
  confirmCancel: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border },
  confirmCancelText: { fontSize: 16, fontWeight: '600', color: colors.purple },
  confirmPrimary: { backgroundColor: colors.purple },
  confirmDanger: { backgroundColor: colors.danger },
  confirmPrimaryText: { fontSize: 16, fontWeight: '600', color: '#fff', textAlign: 'center' },
});
