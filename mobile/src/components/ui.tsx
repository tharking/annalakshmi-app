import React, { forwardRef, useImperativeHandle, useRef, useState } from 'react';
import {
  AccessibilityInfo, ActivityIndicator, findNodeHandle, Image, Modal, Platform, Pressable, RefreshControl, ScrollView, StyleSheet,
  Text, TextInput, useWindowDimensions, View, type TextInputProps,
} from 'react-native';
import { NavigationContext } from '@react-navigation/native';
import { Ionicons } from '@expo/vector-icons';
import { SafeAreaView } from 'react-native-safe-area-context';
import { colors, fonts, radius, shadow, spacing, typography } from '../theme';
import type { Menu, Shelter } from '../api/types';

export interface ScreenHandle {
  /** Scroll the screen's list to a content offset (exact-card
   * landings, e.g. Sewa Feed View Signup). */
  scrollToOffset: (y: number) => void;
}
export const Screen = forwardRef<ScreenHandle, {
  children: React.ReactNode; scroll?: boolean;
  /** Sticky bar pinned under the scroll area (assign/save bars). */
  footer?: React.ReactNode;
  /** Pull-to-refresh for list screens (issue #82). Native only;
   * web lists rely on polling + foreground refetch. */
  onRefresh?: () => void;
  refreshing?: boolean;
  /** Infinite lists (Sewa Feed): fired when the scroll position
   * nears the bottom. The caller guards loading / no-more-pages /
   * error, so repeat fires while parked at the bottom are safe. */
  onEndReached?: () => void;
}>(function Screen(
  { children, scroll = true, footer, onRefresh, refreshing, onEndReached },
  ref,
) {
  const scrollRef = useRef<ScrollView>(null);
  useImperativeHandle(ref, () => ({
    scrollToOffset: (y: number) => {
      scrollRef.current?.scrollTo({ y: Math.max(0, y), animated: true });
    },
  }), []);
  const inner = <View style={styles.content}>{children}</View>;
  return (
    <SafeAreaView style={styles.screen} edges={['top', 'left', 'right']}>
      {scroll ? (
        <ScrollView ref={scrollRef} contentContainerStyle={styles.scroll}
          onScroll={onEndReached ? (e) => {
            const { contentOffset, contentSize, layoutMeasurement } =
              e.nativeEvent;
            // Within one screenful of the bottom: start the next
            // page before the reader actually runs out of cards.
            if (contentOffset.y + layoutMeasurement.height
              >= contentSize.height - layoutMeasurement.height) {
              onEndReached();
            }
          } : undefined}
          scrollEventThrottle={onEndReached ? 200 : undefined}
          refreshControl={onRefresh ? (
            <RefreshControl refreshing={Boolean(refreshing)}
              onRefresh={onRefresh} tintColor={colors.purple}
              colors={[colors.purple]} />
          ) : undefined}>
          {inner}
        </ScrollView>
      ) : inner}
      {footer ? <View style={styles.footer}>{footer}</View> : null}
      {/* Global confirm host: confirmAction() renders here, on every
          platform. Alert.alert is a silent no-op on web (audit P0-1). */}
      <ConfirmHost />
    </SafeAreaView>
  );
});

/**
 * Branding, once. The logo already carries the name and tagline, so no
 * tagline text is repeated under it; Sewa Seattle stays as one small
 * row. Compact is the default so the first screen is content, not
 * branding (audit §4).
 */
export function SewaByline({ large = false }: { large?: boolean }) {
  return (
    <View style={[styles.sewaRow, large && styles.sewaRowLarge]}
      accessibilityLabel="Annalakshmi by Sewa Seattle">
      <Text style={[styles.byline, large && styles.bylineLarge]}>by</Text>
      <Image source={require('../../assets/sewa-seattle-logo.jpg')}
        style={[styles.sewaLogo, large && styles.sewaLogoLarge]}
        resizeMode="contain" accessibilityLabel="Sewa Seattle logo" />
      <Text style={[styles.bylineStrong, large && styles.bylineStrongLarge]}>
        Sewa Seattle
      </Text>
    </View>
  );
}

export function LogoHeader({ compact = true, large = false, showSewa = true }: {
  compact?: boolean; large?: boolean; showSewa?: boolean;
}) {
  return (
    <View style={[styles.logoWrap, compact && styles.logoWrapCompact]}>
      <Image source={require('../../assets/annalakshmi-logo.png')}
        style={compact ? styles.logoSmall : large ? styles.logoLarge : styles.logo}
        resizeMode="contain"
        accessibilityLabel="Annalakshmi logo" />
      {showSewa ? <SewaByline large={!compact} /> : null}
    </View>
  );
}

export function AppIcon({ name, size = 24, color }: {
  name: keyof typeof Ionicons.glyphMap; size?: number; color: string;
}) {
  return <Ionicons name={name} size={size} color={color}
    accessibilityElementsHidden importantForAccessibility="no-hide-descendants" />;
}

export function Button({ title, onPress, variant = 'primary', disabled, loading, icon }: {
  title: string; onPress: () => void; variant?: 'primary' | 'secondary' | 'danger' | 'ghost' | 'gold' | 'light';
  disabled?: boolean; loading?: boolean; icon?: keyof typeof Ionicons.glyphMap;
}) {
  const busy = disabled || loading;
  return (
    <Pressable onPress={onPress} disabled={busy} accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ disabled: Boolean(busy), busy: Boolean(loading) }}
      style={({ pressed }) => [styles.button, styles[variant], pressed && styles.pressed, busy && styles.disabled]}>
      {loading ? <ActivityIndicator
          color={variant === 'primary' ? '#fff' : variant === 'gold' ? colors.purpleDeep
            : variant === 'danger' ? colors.danger : colors.purple} />
        : <View style={styles.buttonInner}>
            {icon ? <AppIcon name={icon} size={20}
              color={variant === 'primary' ? '#fff' : variant === 'gold' ? colors.purpleDeep
                : variant === 'danger' ? colors.danger : colors.purple} /> : null}
            <Text style={[styles.buttonText,
              variant === 'secondary' && styles.buttonTextSecondary,
              variant === 'gold' && styles.buttonTextGold,
              variant === 'ghost' && styles.buttonTextGhost,
              variant === 'danger' && { color: colors.danger },
              variant === 'light' && styles.buttonTextLight]}>{title}</Text>
          </View>}
    </Pressable>
  );
}

/** Quiet tertiary action: chevron link, no underline. Screens get
 * ONE solid-purple primary Button; secondary is tinted purple. */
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
    <ScrollView horizontal showsHorizontalScrollIndicator={false}
      contentContainerStyle={styles.filterRow}>
      {options.map(([key, label]) => (
        <Chip key={key} label={label} selected={value === key}
          onPress={() => onChange(key)} />
      ))}
    </ScrollView>
  );
}

export function TextField({ label, hint, required, ...props }: {
  label?: string; hint?: string; required?: boolean;
} & TextInputProps) {
  const [focused, setFocused] = useState(false);
  const shownLabel = label && required && !/\(required\)/i.test(label)
    ? `${label} (required)` : label;
  const accessibilityLabel = props.accessibilityLabel && required
    && !/\brequired\b/i.test(props.accessibilityLabel)
    ? `${props.accessibilityLabel}, required`
    : props.accessibilityLabel ?? shownLabel;
  const webProps = Platform.OS === 'web' && required
    ? ({ 'aria-required': true } as Record<string, unknown>) : {};
  return (
    <View style={styles.field}>
      {shownLabel ? <Text style={styles.label}>{shownLabel}</Text> : null}
      <TextInput {...props} {...webProps}
        accessibilityLabel={accessibilityLabel}
        placeholderTextColor={colors.muted}
        onFocus={(e) => { setFocused(true); props.onFocus?.(e); }}
        onBlur={(e) => { setFocused(false); props.onBlur?.(e); }}
        style={[styles.input, focused && styles.inputFocused]} />
      {hint ? <Text style={typography.small}>{hint}</Text> : null}
    </View>
  );
}

/** Result count announced politely when filters change (#27). */
export function ResultCount({ children }: { children: React.ReactNode }) {
  return (
    <Text style={typography.small} accessibilityLiveRegion="polite"
      accessibilityRole="text">{children}</Text>
  );
}

export type CardAccent = 'maroon' | 'purple' | 'gold' | 'green' | 'none';
/** Card with an optional left accent bar (designer-mock Signup rows):
 * maroon = needs a family, gold = waiting, green = confirmed,
 * purple = partially covered / grouped. Status text always says
 * the state too; colour only ranks. */
export function Card({ children, accent = 'none' }: {
  children: React.ReactNode; accent?: CardAccent;
}) {
  return (
    <View style={[styles.card,
      accent !== 'none' && styles[`cardAccent_${accent}`]]}>
      {children}
    </View>
  );
}

/** Screen header hierarchy from the designer mocks: maroon eyebrow,
 * large title, one-line subtitle, gold rule. Used on Signups and
 * Manage so every tab ranks the same way Home does. */
export function ScreenHeader({ eyebrow, title, subtitle }: {
  eyebrow: string; title: string; subtitle?: string;
}) {
  return (
    <View style={styles.screenHeader}>
      <Text style={styles.screenEyebrow}>{eyebrow}</Text>
      <Text style={typography.largeTitle}>{title}</Text>
      {subtitle ? <Text style={typography.small}>{subtitle}</Text> : null}
      <View style={styles.goldRule} />
    </View>
  );
}

/** Cooking / Delivering as two tinted one-job tiles (mock widget
 * treatment) instead of one flat text line. A missing family reads
 * as an amber tile, so the open role is visible at a glance. */
export function RoleTiles({ cook, delivery }: {
  cook: { label: string; name?: string; avatar?: React.ReactNode;
    emptyLabel?: string; familyId?: string | number | null };
  delivery: { label: string; name?: string; avatar?: React.ReactNode;
    emptyLabel?: string; familyId?: string | number | null };
}) {
  const navigation = React.useContext(NavigationContext) as {
    navigate: (route: string, params: object) => void;
  } | null;
  const tile = (r: typeof cook) => {
    const inner = (<>
      <Text style={styles.roleTileLabel}>{r.label}</Text>
      <View style={styles.roleTileRow}>
        {r.avatar}
        <Text style={[styles.roleTileName,
          !r.name && styles.roleTileNameOpen]} numberOfLines={2}>
          {r.name ?? r.emptyLabel ?? 'Needs a family'}
          {r.familyId && r.name ? ' ›' : ''}
        </Text>
      </View>
    </>);
    const style = [styles.roleTile,
      r.name ? styles.roleTileFilled : styles.roleTileOpen];
    // Bubble + name tap opens the one Family details landing.
    return r.familyId && r.name && navigation ? (
      <Pressable key={r.label} accessibilityRole="button"
        accessibilityLabel={`Open ${r.name} family details`}
        onPress={() => navigation.navigate('FamilyDetail', {
          familyId: r.familyId })}
        style={({ pressed }) => [...style,
          pressed && styles.pressed]}>
        {inner}
      </Pressable>
    ) : (
      <View key={r.label} style={style}>{inner}</View>
    );
  };
  return (
    <View style={styles.roleTiles}>
      {tile(cook)}
      {tile(delivery)}
    </View>
  );
}

export type ChipTone = 'needs' | 'confirmed' | 'partial' | 'award' | 'waiting' | 'neutral';
/** Status is never colour alone: the label always says the state;
 * tone only ranks it (amber needs, green confirmed, purple partial,
 * gold award, red waiting). */
export function statusTone(label: string): ChipTone {
  const l = label.toLowerCase();
  if (/needs a family|needs attention|needs a check|unassigned|open roles|looking for/.test(l)) return 'needs';
  if (/waiting|not confirmed|not set|pending|asked/.test(l)) return 'waiting';
  if (/cook confirmed|driver confirmed|partial/.test(l)) return 'partial';
  if (/confirmed|on track|joined|completed|approved|last used|on this shelter|^on$/.test(l)) return 'confirmed';
  if (/platinum|gold|silver|award/.test(l)) return 'award';
  return 'neutral';
}
export function Chip({ label, selected, onPress, tone }: {
  label: string; selected?: boolean; onPress?: () => void; tone?: ChipTone;
}) {
  if (!onPress) {
    const t = tone ?? statusTone(label);
    return (
      <View accessibilityRole="text" accessibilityLabel={label}
        style={[styles.statusPill, styles[`status_${t}`]]}>
        <View style={[styles.statusDot, styles[`statusDot_${t}`]]} />
        <Text style={[styles.statusText, styles[`statusText_${t}`]]}>{label}</Text>
      </View>
    );
  }
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={label}
      accessibilityState={{ selected: Boolean(selected) }} hitSlop={4}
      style={({ pressed }) => [styles.chip, selected && styles.chipSelected, pressed && styles.pressed]}>
      {selected ? <Text style={styles.chipCheck}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants">✓</Text> : null}
      <Text style={[styles.chipText, selected && styles.chipTextSelected]}>{label}</Text>
    </Pressable>
  );
}

/** Shared recipe detail: ingredients/supplies per batch, scaling to
 * the Signup's meals, prep steps/time. Expandable in menu + invite. */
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
export function ListRow({ title, subtitle, badgeCount, badgeLabel, onPress, disabled, icon, avatarName, tone = 'plain' }: {
  title: string; subtitle?: string;
  badgeCount?: number; badgeLabel?: string;
  onPress?: () => void; disabled?: boolean;
  icon?: keyof typeof Ionicons.glyphMap; avatarName?: string;
  /** Tinted widget surface (Manage hub ranking): purple/maroon/
   * gold/green destinations read as different jobs, not one list. */
  tone?: WidgetTone;
}) {
  const showBadge = badgeCount !== undefined && badgeCount > 0;
  const label = [title, subtitle,
    showBadge ? (badgeLabel ?? `${badgeCount} waiting`) : null,
  ].filter(Boolean).join('. ');
  return (
    <Pressable onPress={onPress} disabled={disabled || !onPress}
      accessibilityRole={onPress ? 'button' : 'text'} accessibilityLabel={label}
      accessibilityState={{ disabled: Boolean(disabled) }}
      style={({ pressed }) => [styles.listRow, styles[`listRow_${tone}`],
        showBadge && styles.listRowWaiting,
        pressed && styles.pressed, disabled && styles.disabled]}>
      {avatarName ? <Avatar name={avatarName} /> : icon ? (
        <View style={[styles.listRowIcon,
          tone !== 'plain' && styles.listRowIconTinted]}>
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
      <Text style={[typography.small, { flexShrink: 1 }]}>{label}</Text>
    </View>
  );
}

/** Shelter radio list, minimal: search + first five, show-all on
 * demand, so signup is not a wall of shelters before the form.
 * The selected shelter always stays visible. */
export function ShelterPicker({ shelters, selectedId, onSelect, offlineNote, label = 'Shelter' }: {
  shelters: Shelter[]; selectedId?: Shelter['id'];
  onSelect: (s: Shelter) => void; offlineNote?: boolean;
  label?: string;
}) {
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  const q = query.trim().toLowerCase();
  const matches = shelters.filter((s) => !q
    || s.name.toLowerCase().includes(q)
    || (s.city ?? '').toLowerCase().includes(q));
  const visible = showAll || q ? matches : matches.slice(0, 5);
  const selected = shelters.find(
    (s) => String(s.id) === String(selectedId));
  const rows = selected && !visible.some(
    (s) => String(s.id) === String(selected.id))
    ? [selected, ...visible] : visible;
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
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
          accessibilityState={{
            selected: String(s.id) === String(selectedId) }}
          style={[styles.shelterRow,
            String(s.id) === String(selectedId)
            && styles.shelterSelected]}>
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
  // Custom switch (Kamal, Dec 25): the native Switch rendered as a
  // bare grey dot on Android. Green/grey track, white thumb and an
  // ON/OFF label make the state unmistakable. Sizes are relative to
  // screen height with clamp guardrails only.
  const { height } = useWindowDimensions();
  const clamp = (v: number, lo: number, hi: number) =>
    Math.min(hi, Math.max(lo, v));
  const trackH = clamp(height * 0.038, 28, 36);
  const trackW = trackH * 1.9;
  const thumb = trackH * 0.78;
  const pad = (trackH - thumb) / 2;
  return (
    <Pressable onPress={() => onChange(!value)} disabled={disabled}
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityHint={description}
      accessibilityState={{ checked: value }}
      style={({ pressed }) => [styles.toggleRow,
        { minHeight: Math.max(44, trackH * 1.4) },
        pressed && styles.pressed]}>
      <View style={styles.toggleText}>
        <Text style={typography.body}>{label}</Text>
        {description ? <Text style={typography.small}>{description}</Text> : null}
      </View>
      {/* Display only: the row handles the tap, so a tap on the switch
          itself cannot toggle twice. */}
      <View pointerEvents="none" accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
        style={{ width: trackW, height: trackH,
          borderRadius: trackH / 2,
          backgroundColor: value ? colors.success : colors.switchOff,
          justifyContent: 'center' }}>
        <Text style={{ position: 'absolute',
          [value ? 'left' : 'right']: pad + 2,
          fontFamily: fonts.bold, fontSize: trackH * 0.34,
          color: '#FFFFFF' }}>{value ? 'ON' : 'OFF'}</Text>
        <View style={{ width: thumb, height: thumb,
          borderRadius: thumb / 2, backgroundColor: '#FFFFFF',
          alignSelf: value ? 'flex-end' : 'flex-start',
          marginHorizontal: pad }} />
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
export function Loading({ label }: { label?: string } = {}) {
  return (
    <View style={styles.state} accessibilityRole="progressbar"
      accessibilityLabel={label ?? 'Loading'}>
      <ActivityIndicator color={colors.purple} size="large" />
      {label ? <Text style={typography.small}>{label}</Text> : null}
    </View>
  );
}
/** Empty state always names the next action: pass actionTitle +
 * onAction for the one next step (or a message that says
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
  const hostId = React.useRef<symbol | undefined>(undefined);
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
  // Hooks must run on every render, before the early return below:
  // returning first and calling hooks only once a request arrives
  // changes the hook count and crashes ("Rendered more hooks than
  // during the previous render") the moment any confirm opens,
  // e.g. Sign out on Profile.
  const titleRef = React.useRef<Text>(null);
  React.useEffect(() => {
    if (!request || !isActiveHost) return;
    // findNodeHandle throws on web, which crashed every confirm
    // there. The web Modal already moves focus into the dialog.
    const tag = Platform.OS !== 'web' && titleRef.current
      ? findNodeHandle(titleRef.current) : null;
    if (tag) AccessibilityInfo.setAccessibilityFocus(tag);
    AccessibilityInfo.announceForAccessibility(
      `${request.title}. ${request.message}`);
  }, [request?.id, isActiveHost]); // eslint-disable-line react-hooks/exhaustive-deps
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
          <Text ref={titleRef} style={styles.confirmTitle}>{request.title}</Text>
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
  screen: { flex: 1, backgroundColor: colors.paper },
  scroll: { flexGrow: 1 },
  footer: { width: '100%', maxWidth: 720, alignSelf: 'center',
    borderTopWidth: 1, borderTopColor: colors.hairline,
    backgroundColor: colors.surface, padding: spacing.md, gap: spacing.sm },
  content: { padding: spacing.md, gap: spacing.md, width: '100%',
    maxWidth: 720, alignSelf: 'center' },
  logoWrap: { alignItems: 'center', gap: spacing.xs, paddingVertical: spacing.md },
  logoWrapCompact: { paddingVertical: spacing.sm },
  logo: { width: 220, height: 220 }, logoLarge: { width: 280, height: 280 },
  logoSmall: { width: 88, height: 88 },
  sewaRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: spacing.sm },
  // Landing lockup matches the WhatsApp profile composition:
  // by + official square Sewa Seattle logo (whole, uncropped) + name.
  sewaRowLarge: { gap: 10, marginTop: spacing.xs },
  sewaLogo: { width: 28, height: 28, borderRadius: 6 },
  sewaLogoLarge: { width: 44, height: 44, borderRadius: 8 },
  byline: { ...typography.small, color: colors.muted },
  bylineLarge: {
    fontFamily: fonts.regular, fontSize: 18, lineHeight: 24,
    fontStyle: 'italic', color: colors.purpleDeep,
  },
  bylineStrong: { ...typography.small, fontFamily: fonts.bold, color: colors.text },
  bylineStrongLarge: {
    fontFamily: fonts.bold, fontSize: 19, lineHeight: 24, color: colors.purpleDeep,
  },
  sewaText: { fontSize: 13, color: colors.muted },
  // Primary leads: solid deep purple. Secondary tinted, danger
  // tinted, ghost a quiet chevron-style link (no underline).
  button: { borderRadius: radius.md, minHeight: 52, paddingVertical: 14,
    paddingHorizontal: spacing.md, alignItems: 'center', justifyContent: 'center' },
  primary: { backgroundColor: colors.purple, ...shadow },
  secondary: { backgroundColor: colors.purpleTint },
  gold: { backgroundColor: colors.goldBright },
  light: { backgroundColor: '#FFFFFF' },
  danger: { backgroundColor: colors.dangerTint },
  ghost: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10,
    paddingHorizontal: 4, alignItems: 'flex-start' },
  pressed: { opacity: 0.82 }, disabled: { opacity: 0.45 },
  buttonInner: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  buttonText: { color: '#fff', fontFamily: fonts.bold, fontSize: 16 },
  buttonTextSecondary: { color: colors.purple },
  buttonTextGold: { color: colors.purpleDeep },
  buttonTextLight: { color: colors.purpleDeep },
  buttonTextGhost: { color: colors.purple, fontFamily: fonts.semibold },
  filterRow: { flexDirection: 'row', gap: 8, paddingVertical: 2, paddingRight: spacing.md },
  field: { gap: spacing.sm },
  label: { fontFamily: fonts.semibold, fontSize: 14, color: colors.text },
  input: { backgroundColor: colors.inputFill, borderWidth: 1.5,
    borderColor: colors.muted, borderRadius: radius.md,
    paddingHorizontal: spacing.md, paddingVertical: 13,
    fontFamily: fonts.regular, fontSize: 16, color: colors.text, minHeight: 52 },
  inputFocused: { borderColor: colors.purple, backgroundColor: colors.surface },
  card: { backgroundColor: colors.surface, borderRadius: radius.lg,
    padding: spacing.md, gap: spacing.sm, borderWidth: 1,
    borderColor: colors.hairline, ...shadow },
  cardAccent_maroon: { borderLeftWidth: 5, borderLeftColor: colors.maroon },
  cardAccent_purple: { borderLeftWidth: 5, borderLeftColor: colors.purple },
  cardAccent_gold: { borderLeftWidth: 5, borderLeftColor: colors.goldBright },
  cardAccent_green: { borderLeftWidth: 5, borderLeftColor: colors.success },
  screenHeader: { gap: 4 },
  screenEyebrow: { ...typography.sectionLabel, color: colors.maroon },
  goldRule: { width: 36, height: 3, borderRadius: 2, marginTop: 4,
    backgroundColor: colors.goldBright },
  roleTiles: { flexDirection: 'row', gap: spacing.sm },
  roleTile: { flex: 1, borderRadius: radius.md, padding: spacing.sm,
    gap: 4, minHeight: 64 },
  roleTileFilled: { backgroundColor: colors.purpleTint },
  roleTileOpen: { backgroundColor: colors.warningTint },
  roleTileLabel: { ...typography.sectionLabel, fontSize: 11,
    color: colors.purple },
  roleTileRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  roleTileName: { flex: 1, fontFamily: fonts.semibold, fontSize: 14.5,
    lineHeight: 19, color: colors.text },
  roleTileNameOpen: { color: colors.warning },
  chip: { flexDirection: 'row', gap: 6, backgroundColor: colors.surface, borderWidth: 1,
    borderColor: colors.hairline, borderRadius: radius.pill,
    minHeight: 44, paddingHorizontal: 16, paddingVertical: 8,
    alignSelf: 'flex-start', alignItems: 'center', justifyContent: 'center' },
  chipSelected: { backgroundColor: colors.purple, borderColor: colors.purpleDeep, borderWidth: 2 },
  chipCheck: { color: '#fff', fontFamily: fonts.bold, fontSize: 14 },
  chipText: { color: colors.text, fontFamily: fonts.semibold, fontSize: 14 },
  chipTextSelected: { color: '#fff', fontFamily: fonts.bold },
  statusPill: { flexDirection: 'row', alignItems: 'center', gap: 6,
    borderRadius: radius.pill, paddingHorizontal: 12, paddingVertical: 6,
    alignSelf: 'flex-start', minHeight: 32 },
  statusDot: { width: 7, height: 7, borderRadius: 4 },
  statusText: { fontFamily: fonts.semibold, fontSize: 13 },
  status_needs: { backgroundColor: colors.warningTint },
  statusDot_needs: { backgroundColor: colors.warning },
  statusText_needs: { color: colors.warning },
  status_confirmed: { backgroundColor: colors.successTint },
  statusDot_confirmed: { backgroundColor: colors.success },
  statusText_confirmed: { color: colors.success },
  status_partial: { backgroundColor: colors.purpleTint },
  statusDot_partial: { backgroundColor: colors.purple },
  statusText_partial: { color: colors.purple },
  status_award: { backgroundColor: colors.goldTint },
  statusDot_award: { backgroundColor: colors.goldText },
  statusText_award: { color: colors.goldText },
  status_waiting: { backgroundColor: colors.dangerTint },
  statusDot_waiting: { backgroundColor: colors.danger },
  statusText_waiting: { color: colors.danger },
  status_neutral: { backgroundColor: colors.inputFill },
  statusDot_neutral: { backgroundColor: colors.muted },
  statusText_neutral: { color: colors.muted },
  listRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md,
    minHeight: 64, backgroundColor: colors.surface, borderWidth: 1,
    borderColor: colors.hairline, borderRadius: radius.lg,
    paddingHorizontal: spacing.md, paddingVertical: spacing.sm, ...shadow },
  listRow_plain: { backgroundColor: colors.surface },
  listRow_purple: { backgroundColor: colors.purpleTint, borderColor: 'transparent' },
  listRow_maroon: { backgroundColor: colors.maroonTint, borderColor: 'transparent' },
  listRow_gold: { backgroundColor: colors.goldTint, borderColor: 'transparent' },
  listRow_green: { backgroundColor: colors.successTint, borderColor: 'transparent' },
  listRowWaiting: { borderLeftWidth: 5, borderLeftColor: colors.maroon },
  listRowIconTinted: { backgroundColor: colors.surface },
  listRowText: { flex: 1, gap: 2 },
  listRowIcon: { width: 44, height: 44, borderRadius: 14,
    backgroundColor: colors.purpleTint, alignItems: 'center', justifyContent: 'center' },
  avatar: { backgroundColor: colors.purple, alignItems: 'center', justifyContent: 'center' },
  avatarText: { color: '#fff', fontFamily: fonts.bold, fontSize: 15 },
  iconLabel: { flexDirection: 'row', alignItems: 'center', gap: 6,
    maxWidth: '100%' },
  listRowTitle: { fontFamily: fonts.semibold, fontSize: 16, color: colors.text },
  badge: { minWidth: 28, height: 28, borderRadius: 14, paddingHorizontal: 8,
    backgroundColor: colors.maroon, alignItems: 'center', justifyContent: 'center' },
  badgeText: { color: '#fff', fontFamily: fonts.bold, fontSize: 14 },
  chevron: { fontSize: 24, color: colors.muted },
  shelterRow: { backgroundColor: colors.surface, borderWidth: 1.5,
    borderColor: colors.hairline, borderRadius: radius.md,
    padding: spacing.md, minHeight: 52, justifyContent: 'center' },
  shelterSelected: { borderColor: colors.purple, backgroundColor: colors.purpleTint },
  warning: { color: colors.warning, fontFamily: fonts.regular, fontSize: 14 },
  toggleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md,
    paddingVertical: spacing.sm, minHeight: 52 },
  toggleText: { flex: 1, gap: 2 },
  checkRow: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md,
    paddingVertical: spacing.sm, minHeight: 52 },
  checkBox: { width: 26, height: 26, borderRadius: 8, borderWidth: 2,
    borderColor: colors.purple, alignItems: 'center', justifyContent: 'center',
    backgroundColor: colors.surface, marginTop: 2 },
  checkBoxChecked: { backgroundColor: colors.purple },
  checkMark: { color: '#fff', fontSize: 16, fontWeight: '700', lineHeight: 18 },
  state: { padding: spacing.xl, alignItems: 'center' },
  noticeBox: { borderRadius: radius.md, padding: spacing.md },
  notice_info: { backgroundColor: colors.purpleTint },
  notice_success: { backgroundColor: colors.successTint },
  notice_error: { backgroundColor: colors.dangerTint },
  notice: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, color: colors.purple },
  confirmBackdrop: { flex: 1, backgroundColor: 'rgba(33, 22, 49, 0.55)',
    alignItems: 'center', justifyContent: 'center', padding: spacing.lg },
  confirmBackdropTap: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  confirmCard: { width: '100%', maxWidth: 420, backgroundColor: colors.surface,
    borderRadius: radius.lg, padding: spacing.lg, gap: spacing.md, ...shadow },
  confirmTitle: { fontFamily: fonts.bold, fontSize: 19, lineHeight: 25, color: colors.text },
  confirmMessage: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 23, color: colors.text },
  confirmButtons: { flexDirection: 'row', gap: spacing.sm, marginTop: spacing.xs },
  confirmButton: { flex: 1, minHeight: 52, borderRadius: radius.md,
    alignItems: 'center', justifyContent: 'center', paddingHorizontal: spacing.md },
  confirmCancel: { backgroundColor: colors.purpleTint },
  confirmCancelText: { fontFamily: fonts.semibold, fontSize: 16, color: colors.purple },
  confirmPrimary: { backgroundColor: colors.purple },
  confirmDanger: { backgroundColor: colors.danger },
  confirmPrimaryText: { fontFamily: fonts.semibold, fontSize: 16, color: '#fff', textAlign: 'center' },
});

/** Eyebrow label above a title (designer-mock hierarchy, Dec 25):
 * small maroon caps naming the surface, so the title can be short. */
export function Eyebrow({ children }: { children: React.ReactNode }) {
  return <Text style={widgetStyles.eyebrow}>{children}</Text>;
}

export type WidgetTone = 'plain' | 'purple' | 'maroon' | 'gold' | 'green';
/** One-job widget card: title + one informative line + status pill,
 * whole card tappable. Tinted surfaces rank cards (mock audit):
 * plain = work, purple/maroon/gold tints = status/reminder/seva. */
export function WidgetCard({ title, body, pill, tone = 'plain', icon, onPress }: {
  title: string; body?: string; pill?: string; tone?: WidgetTone;
  icon?: keyof typeof Ionicons.glyphMap; onPress?: () => void;
}) {
  const inner = (
    <>
      {icon ? (
        <View style={widgetStyles.widgetIcon}>
          <AppIcon name={icon} size={22} color={colors.purple} />
        </View>) : null}
      <View style={widgetStyles.widgetText}>
        <Text style={typography.bodyStrong}>{title}</Text>
        {body ? <Text style={typography.small}>{body}</Text> : null}
      </View>
      {pill ? <Chip label={pill} /> : null}
      {onPress ? <Text style={styles.chevron}
        accessibilityElementsHidden importantForAccessibility="no">›</Text> : null}
    </>
  );
  const style = [widgetStyles.widget, widgetStyles[`widget_${tone}`]];
  if (!onPress) return <View style={style}>{inner}</View>;
  return (
    <Pressable onPress={onPress} accessibilityRole="button"
      accessibilityLabel={[title, body, pill].filter(Boolean).join('. ')}
      style={({ pressed }) => [...style, pressed && styles.pressed]}>
      {inner}
    </Pressable>
  );
}

/** Stat tiles: big number + label, each optionally tappable.
 * Replaces totals sentences (organizer/history) with scannable,
 * actionable numbers. Values must come from real summary data. */
export function StatTiles({ tiles }: {
  tiles: { value: string | number; label: string; onPress?: () => void }[];
}) {
  const { width } = useWindowDimensions();
  // Four across leaves no room for "82.35%" on a phone: two by two.
  const tileStyle = [widgetStyles.tile,
    tiles.length === 4 && width < 600 && widgetStyles.tileHalf];
  return (
    <View style={widgetStyles.tiles}>
      {tiles.map((t) => {
        const inner = (
          <>
            <Text style={widgetStyles.tileValue}>{t.value}</Text>
            <Text style={widgetStyles.tileLabel}>{t.label}</Text>
          </>
        );
        return t.onPress ? (
          <Pressable key={t.label} onPress={t.onPress}
            accessibilityRole="button"
            accessibilityLabel={`${t.value} ${t.label}`}
            style={({ pressed }) => [tileStyle, pressed && styles.pressed]}>
            {inner}
          </Pressable>
        ) : (
          <View key={t.label} style={tileStyle}
            accessibilityRole="text"
            accessibilityLabel={`${t.value} ${t.label}`}>{inner}</View>
        );
      })}
    </View>
  );
}

const widgetStyles = StyleSheet.create({
  eyebrow: { ...typography.sectionLabel, color: colors.maroon },
  widget: { flexDirection: 'row', alignItems: 'center', gap: spacing.md,
    borderRadius: radius.lg, padding: spacing.md, minHeight: 64,
    borderWidth: 1, borderColor: colors.hairline, ...shadow },
  widget_plain: { backgroundColor: colors.surface },
  widget_purple: { backgroundColor: colors.purpleTint, borderColor: 'transparent' },
  widget_maroon: { backgroundColor: colors.maroonTint, borderColor: 'transparent' },
  widget_gold: { backgroundColor: colors.goldTint, borderColor: 'transparent' },
  widget_green: { backgroundColor: colors.successTint, borderColor: 'transparent' },
  widgetIcon: { width: 44, height: 44, borderRadius: 14,
    backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  widgetText: { flex: 1, gap: 2 },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  tileHalf: { flexBasis: '45%' },
  tile: { flex: 1, backgroundColor: colors.surface, borderRadius: radius.lg,
    borderWidth: 1, borderColor: colors.hairline, paddingVertical: spacing.md,
    paddingHorizontal: spacing.sm, alignItems: 'center', gap: 2, ...shadow },
  tileValue: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 29,
    color: colors.purpleDeep },
  tileLabel: { fontFamily: fonts.semibold, fontSize: 12.5, lineHeight: 16,
    color: colors.muted, textAlign: 'center' },
});

/** Family-home hero: next Signup on a purple-to-maroon gradient
 * (two layered panels; no gradient dependency), gold action inside.
 * Children render in light text — pass light styles. */
export function HeroCard({ children }: { children: React.ReactNode }) {
  return (
    <View style={heroStyles.outer}>
      <View style={heroStyles.maroonBand} />
      <View style={heroStyles.inner}>{children}</View>
    </View>
  );
}
export const heroText = {
  label: { ...typography.sectionLabel, color: colors.goldLight },
  title: { ...typography.title, color: '#fff' },
  body: { ...typography.body, color: '#F3EAFB' },
  small: { ...typography.small, color: '#D9C8EC' },
};
const heroStyles = StyleSheet.create({
  outer: { borderRadius: radius.lg, overflow: 'hidden',
    backgroundColor: colors.purpleDeep, ...shadow },
  maroonBand: { position: 'absolute', right: -60, bottom: -70, width: 220,
    height: 220, borderRadius: 110, backgroundColor: colors.maroon, opacity: 0.55 },
  inner: { padding: spacing.lg, gap: spacing.sm },
});

/** Six-box WhatsApp code entry. One hidden input drives the boxes,
 * so paste/autofill/auto-verify keep working exactly as before. */
export function CodeBoxes({ value, onChangeText, autoFocus }: {
  value: string; onChangeText: (v: string) => void; autoFocus?: boolean;
}) {
  const inputRef = React.useRef<TextInput>(null);
  const [focused, setFocused] = useState(false);
  return (
    <Pressable onPress={() => inputRef.current?.focus()}
      accessibilityRole="button" accessibilityLabel="Enter the 6-digit code">
      <View style={codeStyles.row}>
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <View key={i} style={[codeStyles.box,
            focused && i === Math.min(value.length, 5) && codeStyles.boxActive]}>
            <Text style={codeStyles.digit}>{value[i] ?? ''}</Text>
          </View>
        ))}
      </View>
      <TextInput ref={inputRef} value={value} onChangeText={onChangeText}
        autoFocus={autoFocus} keyboardType="number-pad" maxLength={6}
        textContentType="oneTimeCode" autoComplete="sms-otp"
        accessibilityLabel="6-digit code"
        onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
        style={codeStyles.hidden} />
    </Pressable>
  );
}
const codeStyles = StyleSheet.create({
  row: { flexDirection: 'row', gap: spacing.sm, justifyContent: 'center' },
  box: { width: 48, height: 58, borderRadius: radius.md,
    backgroundColor: colors.inputFill, borderWidth: 1.5,
    borderColor: 'transparent', alignItems: 'center', justifyContent: 'center' },
  boxActive: { borderColor: colors.purple, backgroundColor: colors.surface },
  digit: { fontFamily: fonts.bold, fontSize: 24, color: colors.text },
  hidden: { position: 'absolute', opacity: 0, width: 1, height: 1 },
});

/** Scaled ingredients + packing checklist with persisted checkoff.
 * Grouped by menu item; Packing (trays, bento boxes, gloves,
 * labels, transport, napkins/utensils) always last. */
export function SuppliesChecklist({ lines, onToggle, readOnly }: {
  lines: import('../api/types').SupplyLine[];
  onToggle?: (key: string, checked: boolean) => void;
  readOnly?: boolean;
}) {
  if (!lines.length) return null;
  const groups = [...new Set(lines.map((l) => l.menu_item))];
  const done = lines.filter((l) => l.checked).length;
  return (
    <Card>
      <Text style={typography.heading}>Supplies checklist</Text>
      <Text style={typography.small}>
        Scaled for {lines[0].total_meals} meals · {done} of {lines.length} ready
      </Text>
      {groups.map((group) => (
        <View key={group} style={{ gap: 2 }}>
          <Text style={typography.sectionLabel}>{group}</Text>
          {lines.filter((l) => l.menu_item === group).map((line) => (
            <CheckboxRow key={line.key} label={line.label}
              value={line.checked} disabled={readOnly || !onToggle}
              onChange={(v) => onToggle?.(line.key, v)} />
          ))}
        </View>
      ))}
    </Card>
  );
}
