import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  PixelRatio, Pressable, StyleSheet, Text, View, useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  HomeCoordinatorShelter, HomeShiftRef, HomeSummary,
  HomeSupervisorShelter, HomeVolunteer,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState,
  HeroCard, IconLabel, Loading, Notice, Screen, TextLink,
} from '../components/ui';
import {
  AutoSchedulingStatusCard, lastSuccessfulCookingPartyDate, mainShelterOf,
} from '../components/guardrails';
import { NotificationBell } from '../components/NotificationBell';
import { OnboardingResumeCard } from './OnboardingWizardScreens';
import { FamilyAvatar } from '../components/ProfilePicture';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { LIST_POLL_MS } from '../utils/autoRefresh';
import type { MainStackParamList } from '../navigation/types';
import { colors, fonts, radius, spacing, typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { storage } from '../utils/storage';
import { isPlaceholderFamilyName } from '../utils/displayName';
import { picsSharedLine } from '../utils/picsLabel';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
/** Every Signup-shaped link lands in the one Signups list, preset. */
const sundays = (navigation: Nav, filter: 'needs' | 'mine' | 'open' | 'cook',
  role?: 'cook' | 'delivery' | 'together', shelterId?: string,
  exact?: { date?: string; needs?: string }) =>
  navigation.navigate('Tabs',
    { screen: 'Shifts', params: { filter, role, shelterId,
      date: exact?.date, needs: exact?.needs,
      resetAt: Date.now() } });

/** Approved Home redesign (Kamal, Dec 25): every size derives from
 * the available screen height/width; fixed numbers are clamp
 * guardrails only (incl. the 44dp minimum tap target). */
const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(hi, v));

function useHomeLayout() {
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const tabBar = clamp(0.075 * height, 56, 72);
  const availH = Math.max(0, height - insets.top - insets.bottom - tabBar);
  const fontScale = Math.min(PixelRatio.getFontScale(), 1.3);
  const font = (v: number, lo: number, hi: number) =>
    clamp(v, lo, hi) * fontScale;
  return {
    availH,
    pad: clamp(0.055 * width, 16, 28),
    gap: clamp(0.018 * availH, 8, 18),
    title: font(0.036 * availH, 22, 30),
    heroTitle: font(0.037 * availH, 22, 30),
    heading: font(0.025 * availH, 16, 20),
    body: font(0.02 * availH, 13, 16),
    small: font(0.017 * availH, 11.5, 13.5),
    eyebrow: font(0.015 * availH, 10.5, 12.5),
    buttonH: clamp(0.064 * availH, 44, 54),
    cardRadius: clamp(0.028 * availH, 16, 24),
    widgetPad: clamp(0.02 * availH, 12, 18),
    goldRuleW: clamp(0.09 * width, 28, 44),
  };
}
type HomeLayout = ReturnType<typeof useHomeLayout>;

function RelativeWidget({ layout, title, body, pill, tone = 'plain', onPress }: {
  layout: HomeLayout; title: string; body?: string; pill?: string;
  tone?: 'plain' | 'purple' | 'maroon'; onPress?: () => void;
}) {
  const bg = tone === 'purple' ? colors.purpleTint
    : tone === 'maroon' ? colors.maroonTint : colors.surface;
  const inner = (
    <>
      <View style={styles.flex}>
        <Text style={{ fontFamily: fonts.bold, fontSize: layout.body + 1,
          lineHeight: layout.body * 1.35,
          color: tone === 'maroon' ? colors.maroon : colors.text }}>
          {title}
        </Text>
        {body ? (
          <Text style={{ fontFamily: fonts.regular, fontSize: layout.small + 1,
            lineHeight: (layout.small + 1) * 1.4, color: colors.muted }}>
            {body}
          </Text>) : null}
      </View>
      {pill ? <Chip label={pill} /> : null}
    </>
  );
  const style = [{ flexDirection: 'row' as const, alignItems: 'center' as const,
    gap: layout.gap, backgroundColor: bg, borderRadius: layout.cardRadius,
    padding: layout.widgetPad, minHeight: layout.buttonH + layout.gap,
    borderWidth: 1, borderColor: tone === 'plain' ? colors.hairline : 'transparent' }];
  if (!onPress) return <View style={style}>{inner}</View>;
  return (
    <Pressable onPress={onPress} accessibilityRole="button"
      accessibilityLabel={[title, body, pill].filter(Boolean).join('. ')}
      style={({ pressed }) => [...style, pressed && styles.pressed]}>
      {inner}
    </Pressable>
  );
}

function RelativeTiles({ layout, tiles }: {
  layout: HomeLayout;
  tiles: { value: string | number; label: string; onPress?: () => void }[];
}) {
  return (
    <View style={{ flexDirection: 'row', gap: layout.gap }}>
      {tiles.map((t) => {
        const inner = (
          <>
            <Text style={{ fontFamily: fonts.bold, fontSize: layout.heading + 2,
              color: colors.purple, textAlign: 'center' }}>{t.value}</Text>
            <Text style={{ fontFamily: fonts.regular, fontSize: layout.small,
              color: colors.muted, textAlign: 'center' }}>{t.label}</Text>
          </>
        );
        const style = [{ flex: 1, backgroundColor: colors.purpleTint,
          borderRadius: layout.cardRadius, padding: layout.widgetPad,
          alignItems: 'center' as const, gap: layout.gap / 3 }];
        return t.onPress ? (
          <Pressable key={t.label} onPress={t.onPress} accessibilityRole="button"
            accessibilityLabel={`${t.value} ${t.label}`}
            style={({ pressed }) => [...style, pressed && styles.pressed]}>
            {inner}
          </Pressable>
        ) : <View key={t.label} style={style}>{inner}</View>;
      })}
    </View>
  );
}

function HeroAction({ layout, title, variant, onPress }: {
  layout: HomeLayout; title: string;
  variant: 'light' | 'outline' | 'primary' | 'secondary';
  onPress: () => void;
}) {
  // Outline sits on the purple/maroon hero: solid deep maroon fill
  // with white text and gold border (Kamal, Dec 25: purple text on
  // maroon was unreadable).
  const bg = variant === 'light' ? '#FFFFFF'
    : variant === 'primary' ? colors.purple
    : variant === 'secondary' ? colors.surface : colors.maroon;
  const fg = variant === 'light' || variant === 'secondary'
    ? colors.purple : '#FFFFFF';
  return (
    <Pressable onPress={onPress} accessibilityRole="button"
      accessibilityLabel={title}
      style={({ pressed }) => [{ flex: 1, minHeight: layout.buttonH,
        borderRadius: radius.md, backgroundColor: bg,
        borderWidth: variant === 'outline' || variant === 'secondary' ? 1.5 : 0,
        borderColor: variant === 'outline' ? colors.goldBright : colors.purple,
        alignItems: 'center', justifyContent: 'center',
        paddingHorizontal: layout.pad / 2 }, pressed && styles.pressed]}>
      <Text style={{ fontFamily: fonts.bold, fontSize: layout.body,
        color: fg }}>{title}</Text>
    </Pressable>
  );
}

const longDate = (value: string) => {
  const d = new Date(`${value}T12:00:00`);
  return Number.isNaN(d.getTime()) ? formatDate(value)
    : d.toLocaleDateString(undefined,
      { weekday: 'long', month: 'long', day: 'numeric' });
};

/** Role-first Home (Kamal, Dec 20 2026).
 *
 * One scrolling home, sections ordered by what needs the person:
 * "Needs your attention" first when anything is pending, then the
 * volunteer's next service and Signups ahead, then the unified
 * Organizer section (shelter scope, then lead scope). Numbers
 * (totals, history) are one compact line each, below the work
 * they describe, and setup sits below Organizer so it never
 * competes with serving or organizing. A person with
 * several roles sees each of their sections; nobody sees a section
 * for a role they do not hold in this program. No role tabs: the
 * pending-first order already puts the urgent role on top. */

function SectionTitle({ children }: { children: string }) {
  const layout = useHomeLayout();
  return (
    <Text style={{ fontFamily: fonts.bold, fontSize: layout.heading,
      lineHeight: layout.heading * 1.3, color: colors.text,
      marginTop: layout.gap / 2 }}>{children}</Text>
  );
}

/** One tappable attention line: text + chevron, goes where the
 * work can actually be done. */
function AttentionLine({ children, onPress }: {
  children: React.ReactNode; onPress: () => void;
}) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress}
      style={styles.rowBetween}>
      <Text style={[typography.body, styles.flex]}>{children}</Text>
      <Text style={typography.body}>›</Text>
    </Pressable>
  );
}

const roleLabel = (role?: string | null) => (
  role === 'cook' ? 'Cooking'
    : role === 'delivery' ? 'Delivering'
    : role === 'cook_delivery' ? 'Cooking and delivering' : '');
const openLabel = (roles?: string[]) => (roles ?? [])
  .map((r) => (r === 'cook' ? 'Cook needed' : 'Delivery needed')).join(' · ');
const tierLabel = (tier?: string | null) => (
  tier && tier !== 'none'
    ? `${tier[0].toUpperCase()}${tier.slice(1)}` : 'No level yet');
const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
/** Same rule as Open Signups: past Signups, and today once the
 * service start time has passed, are no longer open to ask for. */
const stillOpenToAsk = (date: string, startTime?: string | null) => {
  const today = localTodayISO();
  if (date > today) return true;
  if (date < today) return false;
  if (!startTime) return true;
  const [h, m] = startTime.split(':').map(Number);
  const start = new Date(); start.setHours(h || 0, m || 0, 0, 0);
  return Date.now() < start.getTime();
};

function VolunteerSection({ vol, reload, joinedShelterNames,
  mainShelterName, mainShelterId, programSlug, organizerView = false }: {
  vol: HomeVolunteer; reload: () => void;
  joinedShelterNames: string[]; mainShelterName?: string;
  mainShelterId?: string;
  programSlug?: string; organizerView?: boolean;
}) {
  const navigation = useNav();
  const layout = useHomeLayout();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const next = vol.next_shift;
  const requestReplacement = async () => {
    if (!next?.offer_id) return;
    const ok = await confirmAction('Find a substitute?',
      'We will ask another family to take this Signup. Your family keeps it until a substitute confirms, so the shelter is never left without food.',
      'Find a substitute');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      await api.requestReplacement(next.offer_id);
      setNotice('We are looking for a substitute. You keep this Signup until another family confirms they can take it.');
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not ask for a substitute.');
    } finally { setBusy(false); }
  };
  return (
    <>
      {/* Joining a shelter is the family's choice. The family
          can turn auto-scheduling on/off here; only an
          organizer sets the main shelter. */}
      {(vol.waiting_for_pics_items ?? []).filter((w) => String(w.date) <= localTodayISO()).map((w) => {
        const shared = picsSharedLine(w.consented_photo_count);
        return (
        <Card key={w.shift_id}>
          <Text style={typography.heading}>
            {shared ? 'Confirm your details' : 'Your pics are needed'}
          </Text>
          <Text style={typography.body}>
            {formatDate(w.date)} · {w.shelter_name}
            {w.total_meals ? ` · ${w.total_meals} meals` : ''}
            {shared ? ` · ${shared}` : ' · no pics yet'}
          </Text>
          <Text style={typography.small}>
            {shared
              ? 'Confirm who attended and the meal so we can make your thank-you post.'
              : 'Add 2 to 4 pics, then confirm who attended and the meal so we can make your thank-you post.'}
          </Text>
          {shared ? (
            <Button title="Confirm details"
              onPress={() => sundays(navigation, 'needs', undefined,
                w.shelter_id)} />
          ) : (
            <Button title="Upload pics"
              onPress={() => navigation.navigate('PhotoUpload',
                { shiftId: w.shift_id })} />
          )}
          {shared ? (
            <TextLink title="Add more pics"
              onPress={() => navigation.navigate('PhotoUpload',
                { shiftId: w.shift_id })} />
          ) : (
            <TextLink title="Confirm details in Signups"
              onPress={() => sundays(navigation, 'needs', undefined,
                w.shelter_id)} />
          )}
        </Card>
        );
      })}
      {vol.pending_offers_count ? (
        <Card>
          <Text style={typography.heading}>
            {vol.pending_offers_count} {plural(vol.pending_offers_count, 'Signup', 'Signups')} for your family, waiting for your reply
          </Text>
          {vol.pending_offers.map((o) => (
            <Text key={o.shift_id} style={typography.body}>
              {formatDate(o.date)} · {o.shelter.name} · {o.total_meals ?? o.meals_needed} meals{o.expires_at ? ` · reply by ${formatDate(o.expires_at.slice(0, 10))}` : ''}
            </Text>
          ))}
          <Button title="Reply in Signups"
            onPress={() => sundays(navigation, 'needs')} />
        </Card>
      ) : null}
      {vol.party_actions.join_requests_pending ? (
        <Card>
          <Text style={typography.heading}>Cook together at your home</Text>
          <Text style={typography.body}>
            {vol.party_actions.join_requests_pending}{' '}
            {plural(vol.party_actions.join_requests_pending, 'family', 'families')}{' '}
            asked to join. As host family, you decide who comes.
          </Text>
          {vol.party_actions.items.map((p) => (
            <Button key={p.party_id} variant="secondary"
              title={`${p.title} · ${formatDate(p.date)}`}
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: p.party_id })} />
          ))}
        </Card>
      ) : null}

      {organizerView && next
        ? <SectionTitle>Your family's next Signup</SectionTitle> : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {next ? (
        <>
          <HeroCard>
            <View style={[styles.nextPill,
              { paddingHorizontal: layout.pad * 0.7,
                paddingVertical: layout.gap * 0.45 }]}>
              <Text style={{ fontFamily: fonts.bold,
                fontSize: layout.eyebrow, letterSpacing: 1,
                color: colors.purpleDeep }}>NEXT SIGNUP</Text>
            </View>
            <Text style={{ fontFamily: fonts.bold,
              fontSize: layout.heroTitle,
              lineHeight: layout.heroTitle * 1.2, color: '#FFFFFF' }}>
              {longDate(next.date)}{next.is_today ? ' · Today' : ''}
            </Text>
            <Text style={{ fontFamily: fonts.semibold,
              fontSize: layout.body, lineHeight: layout.body * 1.4,
              color: '#F3EAFB' }}>
              {[next.shelter.name,
                ...(next.linked_shifts ?? []).map((g) => g.name)].join(' + ')}
              {next.total_meals && next.linked_shifts?.length
                ? ` · ${next.total_meals} meals total`
                : next.meals_needed ? ` · ${next.meals_needed} meals` : ''}
              {next.role ? ` · ${roleLabel(next.role)}` : ''}
              {next.start_time ? ` · ${formatTime(next.start_time)}` : ''}
            </Text>
            <Text style={{ fontFamily: fonts.regular,
              fontSize: layout.small + 1,
              lineHeight: (layout.small + 1) * 1.4, color: '#D9C8EC' }}>
              {next.menu?.length ? next.menu.join(', ')
                : 'Menu not chosen yet — tap Menu below to choose.'}
            </Text>
            {next.open_roles?.length
              ? <Chip label={openLabel(next.open_roles)} /> : null}
            {next.replacement_requested
              ? <Chip label="Looking for a substitute" /> : null}
            <View style={[styles.heroActions, { gap: layout.gap }]}>
              <HeroAction layout={layout} title="Menu" variant="light"
                onPress={() => navigation.navigate('MenuPartyCard',
                  { shiftId: next.shift_id })} />
              {next.party_id ? (
                <HeroAction layout={layout} title="Invite card"
                  variant="outline"
                  onPress={() => navigation.navigate('PartyDetail',
                    { partyId: next.party_id! })} />
              ) : next.role?.includes('delivery') ? (
                <HeroAction layout={layout} title="Delivery"
                  variant="outline"
                  onPress={() => sundays(navigation, 'mine', 'delivery')} />
              ) : (
                <HeroAction layout={layout} title="View Signup"
                  variant="outline"
                  onPress={() => sundays(navigation, 'mine')} />
              )}
            </View>
          </HeroCard>
          {/* Home cleanup (Kamal, Dec 25/28): no Coming up section,
              no duplicate menu widget (the hero Menu
              action covers it), WhatsApp only when off, history
              once at the bottom. Toggles live on Profile. */}
          {vol.whatsapp_messages_enabled === false ? (
            <RelativeWidget layout={layout} tone="purple"
              title="WhatsApp reminders are off"
              body="Turn them on in Profile so Signup offers and reminders reach you."
              onPress={() => navigation.navigate('Tabs',
                { screen: 'Profile' })} />
          ) : null}
          {!next.replacement_requested ? (
            <Pressable accessibilityRole="button" disabled={busy}
              accessibilityLabel="Can't make it? Find a substitute"
              onPress={() => void requestReplacement()}
              style={({ pressed }) => [{ alignItems: 'center',
                minHeight: layout.buttonH, justifyContent: 'center' },
                pressed && styles.pressed]}>
              <Text style={{ fontFamily: fonts.semibold,
                fontSize: layout.body, color: colors.purple }}>
                {busy ? 'Asking…' : "Can't make it? Find a substitute"}
              </Text>
            </Pressable>
          ) : null}
        </>
      ) : (vol.help_signups ?? []).some((x) => x.open_roles?.length)
        && !(vol.waiting_for_pics_items ?? []).length
        && !vol.pending_offers_count
        && !vol.party_actions.join_requests_pending
        && !vol.future_signups.applications.length ? null : (
        <EmptyState title="No Signup assigned yet"
          message="When a Signup is offered to your family it appears here and on WhatsApp. Ask for an open Signup, or cook together with another family."
          actionTitle="See open Signups"
          onAction={() => sundays(navigation, 'open')} />
      )}
      {!next && vol.whatsapp_messages_enabled === false ? (
        <RelativeWidget layout={layout} tone="purple"
          title="WhatsApp reminders are off"
          body="Turn them on in Profile so Signup offers and reminders reach you."
          onPress={() => navigation.navigate('Tabs',
            { screen: 'Profile' })} />
      ) : null}
      {(() => {
        // Issue #79: needing-help only when no next Signup and no
        // action left on the last one; host/delivery needs only,
        // never menu (that duplicates the host's own card).
        const hasAction = Boolean(next
          || (vol.waiting_for_pics_items ?? []).length
          || vol.pending_offers_count
          || vol.party_actions.join_requests_pending
          || vol.future_signups.applications.length);
        const help = hasAction ? [] : (vol.help_signups ?? [])
          .filter((x) => x.open_roles?.length
            && stillOpenToAsk(x.date, x.start_time)).slice(0, 3);
        if (!help.length && !vol.future_signups.applications.length) {
          return null;
        }
        return (<>
          <SectionTitle>Signups needing help</SectionTitle>
          <Card>
            {vol.future_signups.applications.map((a) => (
              <Text key={a.application_id} style={typography.body}>
                Asked for: {formatDate(a.date)} · {a.shelter.name} · {roleLabel(a.role)}
              </Text>
            ))}
            {help.map((x) => {
              const need = openLabel(x.open_roles)
                .replace('Cook needed', 'Needs host')
                .replace('Delivery needed', 'Needs delivery');
              return (
                <Pressable key={x.shift_id} accessibilityRole="button"
                  accessibilityLabel={`${formatDate(x.date)}, ${x.shelter.name}. ${need}. Sign up`}
                  onPress={() => sundays(navigation, 'open', undefined,
                    x.shelter.id,
                    { date: x.date,
                      needs: (x.open_roles ?? []).map((r) =>
                        r === 'cook' ? 'needs_host'
                          : 'needs_delivery').join(',') })}
                  style={styles.accentRow}>
                  <View style={styles.accentRowTop}>
                    <FamilyAvatar name={x.host_family_name ?? x.shelter.name}
                      size={Math.round(layout.buttonH * 0.72)} />
                    <View style={styles.flex}>
                      <Text style={typography.small}>{formatDate(x.date)}
                        {x.total_meals ? ` · ${x.total_meals} meals` : ''}</Text>
                      <Text style={typography.bodyStrong}>
                        {[x.shelter.name,
                          ...(x.linked_shifts ?? []).map((g) => g.name)].join(' + ')}
                      </Text>
                      {need ? <Text style={typography.small}>{need}</Text> : null}
                    </View>
                    <Chip label="Sign up" />
                  </View>
                </Pressable>
              );
            })}
            <TextLink title="See all Signups"
              onPress={() => sundays(navigation, 'open')} />
          </Card>
        </>);
      })()}
      {!vol.auto_scheduling?.auto_scheduling_enabled ? (
      <AutoSchedulingStatusCard
        info={vol.auto_scheduling}
        mainShelterName={mainShelterName
          ?? mainShelterOf(vol.auto_scheduling).name}
        mainShelterId={mainShelterId
          ?? mainShelterOf(vol.auto_scheduling).id}
        joinedShelterNames={joinedShelterNames}
        lastCookingPartyDate={lastSuccessfulCookingPartyDate({
          fallback: vol.auto_scheduling
            ?.last_successful_cooking_party_date
            ?? vol.history.last_served,
        })}
        programSlug={programSlug} onChanged={reload}
        onJoinShelter={() => navigation.navigate('MyShelters')} collapsed />
      ) : null}
      <SectionTitle>Your history</SectionTitle>
      <RelativeTiles layout={layout} tiles={[
        { value: vol.history.services_last_12m, label: 'Services (12 mo)',
          onPress: () => navigation.navigate('MyHistory') },
        { value: vol.history.meals_served, label: 'Meals credited',
          onPress: () => navigation.navigate('MyHistory') },
        { value: vol.history.pending_post_services ?? 0,
          label: 'Thank-you posts waiting' },
      ]} />
      {(() => {
        const last = vol.history.last_signup_date;
        const target = last ?? next?.date;
        if (!target) return null;
        return (
          <Pressable accessibilityRole="button"
            accessibilityLabel={`See your Signups. ${last
              ? `Last Signup ${formatDate(last)}`
              : `Next Signup ${formatDate(target)}`}`}
            onPress={() => sundays(navigation, 'mine', undefined,
              undefined, { date: target })}
            style={styles.rowBetween}>
            <Text style={[typography.body, styles.flex]}>
              See your Signups
              <Text style={typography.small}>
                {'  '}{last ? `Last Signup: ${formatDate(last)}`
                  : `Next Signup: ${formatDate(target)}`}
              </Text>
            </Text>
            <Text style={typography.body}>›</Text>
          </Pressable>
        );
      })()}
    </>
  );
}

function ShelterOrganizerCard({ row }: { row: HomeCoordinatorShelter }) {
  const navigation = useNav();
  const partyItems = row.party_host_pending.items ?? [];
  return (
    <Card>
      <Text style={typography.heading}>{row.shelter.name}</Text>
      <Text style={typography.small}>
        {row.served.families_served_last_12m} families served ·{' '}
        {row.served.meals_last_12m} meals credited (last 12 months) ·{' '}
        {row.queue.queued_volunteers} families in rotation
        ({row.queue.mapped_volunteers} main-shelter families)
      </Text>
      {row.next_available_slot ? (
        <Pressable accessibilityRole="button"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: row.next_available_slot!.shift_id })}
          style={styles.rowBetween}>
          <Text style={[typography.body, styles.flex]}>
            Next open Signup: {formatDate(row.next_available_slot.date)}
            {row.next_available_slot.open_roles?.length
              ? ` · ${openLabel(row.next_available_slot.open_roles)}` : ''}
            {row.upcoming_unfilled_count
              ? ` · ${row.upcoming_unfilled_count} ${plural(row.upcoming_unfilled_count, 'Signup still needs', 'Signups still need')} a family in the next 8 weeks` : ''}
          </Text>
          <Text style={typography.body}>›</Text>
        </Pressable>
      ) : (
        <Text style={typography.body}>
          All published Signups have a family. Add more Signups when ready.
        </Text>
      )}
      {row.queue.applications_pending ? (
        <AttentionLine onPress={() => navigation.navigate('ShelterManage',
          { shelterId: row.shelter.id, shelterName: row.shelter.name,
            section: 'asks to serve' })}>
          {row.queue.applications_pending}{' '}
          {plural(row.queue.applications_pending, 'family', 'families')} asked
          to serve at {row.shelter.name} and{' '}
          {plural(row.queue.applications_pending, 'is', 'are')} waiting for
          your reply.
        </AttentionLine>
      ) : null}
      {partyItems.filter((item) => item.pending_join_requests > 0)
        .map((item) => (
          <AttentionLine key={item.party_id}
            onPress={() => navigation.navigate('PartyDetail',
              { partyId: item.party_id })}>
            {item.pending_join_requests}{' '}
            {plural(item.pending_join_requests, 'family', 'families')}{' '}
            waiting for {item.host_family_name} to reply — {item.title},{' '}
            {formatDate(item.date)}.
          </AttentionLine>
        ))}
      {row.party_host_pending.parties_needing_menu ? (
        <AttentionLine onPress={() => sundays(navigation, 'cook', 'together')}>
          {row.party_host_pending.parties_needing_menu} cook-together{' '}
          {plural(row.party_host_pending.parties_needing_menu,
            'Signup', 'Signups')} at {row.shelter.name} without a menu.
        </AttentionLine>
      ) : null}
      {row.recognition_pending_count ? (
        <AttentionLine onPress={() => navigation.navigate(
          'RecognitionQueue',
          { shelterId: row.shelter.id, shelterName: row.shelter.name,
            tab: 'approve' })}>
          {row.recognition_pending_count} thank-you{' '}
          {plural(row.recognition_pending_count, 'post', 'posts')} to
          approve for {row.shelter.name} — open the Approve queue to read
          each post before approving.
        </AttentionLine>
      ) : null}
      <Button title={`Manage ${row.shelter.name}`} variant="secondary"
        onPress={() => navigation.navigate('ShelterManage',
          { shelterId: row.shelter.id, shelterName: row.shelter.name })} />
    </Card>
  );
}

function LeadOrganizerShelterCard({ row }: { row: HomeSupervisorShelter }) {
  const navigation = useNav();
  const needsAttention = row.upcoming_unfilled_count > 0
    || row.attention.length > 0;
  const otherAttention = row.attention.filter(
    (a) => !a.startsWith('Unfilled shift'));
  return (
    <Pressable accessibilityRole="button"
      accessibilityLabel={`${row.shelter.name}. ${needsAttention ? 'Needs attention. ' : 'On track. '}Manage ${row.shelter.name}`}
      onPress={() => navigation.navigate('ShelterManage',
        { shelterId: row.shelter.id, shelterName: row.shelter.name })}>
      <Card>
        <View style={styles.rowBetween}>
          <Text style={[typography.heading, styles.flex]}>{row.shelter.name}</Text>
          {needsAttention
            ? <Chip label="Needs attention" /> : <Chip label="On track" selected />}
        </View>
        <Text style={typography.body}>
          {row.next_available_slot
            ? `Next unfilled: ${formatDate(row.next_available_slot.date)}`
              + (row.next_available_slot.open_roles?.length
                ? ` · ${openLabel(row.next_available_slot.open_roles)}` : '')
            : row.upcoming_shifts
              ? 'All upcoming Signups have a family'
              : 'No upcoming Signups published'}
          {row.upcoming_unfilled_count
            ? ` · ${row.upcoming_unfilled_count} unfilled in the next 8 weeks`
            : ''}
        </Text>
        <IconLabel icon="refresh"
          label={`${row.queue.queued_volunteers} ${plural(row.queue.queued_volunteers, 'family', 'families')} in rotation`} />
        {otherAttention.map((a) => (
          <Text key={a} style={styles.attention}>{a}</Text>
        ))}
        <Text style={[typography.body, styles.manageLink]}>
          Manage {row.shelter.name} ›
        </Text>
      </Card>
    </Pressable>
  );
}

function LeadOrganizerSection({ sup }: {
  sup: NonNullable<HomeSummary['supervisor']>;
}) {
  const navigation = useNav();
  const t = sup.totals;
  return (
    <>
      <SectionTitle>Shelters</SectionTitle>
      {sup.shelters.length === 0
        ? <EmptyState title="No shelters yet"
            message="Add your first shelter to start scheduling Signups."
            actionTitle="Add a shelter"
            onAction={() => navigation.navigate('ShelterEdit', {})} />
        : sup.shelters.map((row) => (
            <LeadOrganizerShelterCard key={row.shelter.id} row={row} />))}
      {sup.recent_service.length ? (
        <Card>
          <Text style={styles.cardLabel}>Recent service</Text>
          {sup.recent_service.map((r, i) => (
            <Text key={`${r.date}-${i}`} style={typography.body}>
              {formatDate(r.date)} · {r.shelter_name ?? 'Shelter'} ·{' '}
              {r.family_name}
              {r.meals_served ? ` · ${r.meals_served} meals` : ''}
            </Text>
          ))}
        </Card>
      ) : null}
    </>
  );
}

export function HomeScreen() {
  const navigation = useNav();
  const layout = useHomeLayout();
  const {
    currentProgram, user, hasFamily, isVolunteer, isSupervisor,
    isCoordinator, isOrganizer, rolePrograms, pendingSignup, setPendingSignup,
    markJoinedOptimistic, refreshSession, onboarding,
  } = useAuth();
  const [joinBusy, setJoinBusy] = useState(false);
  const [joinError, setJoinError] = useState<string | undefined>();
  const slug = currentProgram?.slug;
  const summary = useAsync(
    () => (slug ? api.homeSummary(slug) : Promise.resolve(undefined)),
    [slug], { pollMs: LIST_POLL_MS });
  // Onboarding resume: AuthContext exposes no setup state, so derive
  // it from family + shelter membership. Dismissal is local only.
  // null = dismissal not loaded yet: never flash the nag, then hide it.
  const [setupDismissed, setSetupDismissed] = useState<boolean | null>(null);
  const setupKey = `setup-dismissed:${user?.phone ?? 'anon'}`;
  useEffect(() => {
    let live = true;
    void storage.getItemAsync(setupKey).then((v) => {
      if (live) setSetupDismissed(v === '1');
    }).catch(() => { if (live) setSetupDismissed(false); });
    return () => { live = false; };
  }, [setupKey]);
  const mappings = useAsync(
    () => (slug && isVolunteer
      ? api.myShelterMappings(slug) : Promise.resolve([])),
    [slug, isVolunteer]);
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  // Returning from My shelters must show the shelter just joined.
  const mappingsLoaded = useRef(false);
  useEffect(() => {
    if (mappings.data) mappingsLoaded.current = true;
  }, [mappings.data]);
  useFocusEffect(useCallback(() => {
    if (mappingsLoaded.current) void mappings.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, isVolunteer]));
  const joinedMappings = (mappings.data ?? [])
    .filter((m) => m.joined ?? m.is_active);
  const joinedShelters = joinedMappings.length;
  const mainMapping = joinedMappings.find(
    (m) => m.is_main_shelter || m.is_main || m.main_shelter);
  const needsFamilyName = Boolean(
    user?.profile_setup_reasons?.includes('family_name')
    || family.data?.needs_family_name
    || (family.data && isPlaceholderFamilyName(family.data.name)));
  const setupSteps: string[] = [];
  if (needsFamilyName) {
    setupSteps.push('add your real family name');
  } else if (!hasFamily && (isVolunteer || (!isSupervisor && !isCoordinator))) {
    setupSteps.push('add your family');
  }
  if (hasFamily && family.data
    && (family.data.members?.length ?? 0) <= 1) {
    setupSteps.push('add your family members');
  }
  // Imported/claimed record, first login: prompt (skippable) to
  // confirm name/family and permission choices. History and
  // thank-you level below are already theirs.
  if (user?.profile_setup_needed && hasFamily) {
    setupSteps.push('confirm your name, family and permissions');
  }
  const data = summary.data;
  // Volunteer view hides every organizer item on Home, even though
  // the summary still carries organizer data for this person.
  const organizerView = isOrganizer;
  const sup = organizerView ? data?.supervisor : undefined;
  const coord = organizerView ? data?.coordinator : undefined;
  const vol = data?.volunteer;
  // Organizer attention only: volunteer offers / party joins have
  // their own cards below, so they are not repeated here.
  const att = organizerView ? data?.attention : undefined;
  const attentionCount = att?.total
    ?? ((coord?.totals.pending_actions ?? 0)
      + (sup && !coord ? sup.pending.pending_actions : 0));
  // Party items are capped per shelter in the summary; any join
  // requests beyond the named parties get one fallback line.
  const partyJoinShown = (coord?.shelters ?? []).reduce(
    (sum, row) => sum + (row.party_host_pending.items ?? [])
      .reduce((n, item) => n + item.pending_join_requests, 0), 0);
  const pendingSlug = pendingSignup.programSlug;
  const alreadyInPending = Boolean(pendingSlug && rolePrograms.some(
    (p) => p.slug === pendingSlug));
  useEffect(() => {
    if (alreadyInPending) setPendingSignup({});
  }, [alreadyInPending, setPendingSignup]);
  const pendingJoinCard = pendingSlug && !alreadyInPending ? (
    <Card>
      <Text style={typography.heading}>Finish joining</Text>
      <Text style={typography.body}>
        You opened a signup link. Join Annalakshmi with this account,
        or clear it if it was not for you.
      </Text>
      {joinError ? <Notice message={joinError} tone="error" /> : null}
      <Button title="Join Annalakshmi" loading={joinBusy}
        onPress={() => void (async () => {
          setJoinBusy(true); setJoinError(undefined);
          try {
            await api.joinProgram(
              pendingSlug, pendingSignup.shelterSlug);
            markJoinedOptimistic(pendingSlug);
            setPendingSignup({});
            await refreshSession();
          } catch (e) {
            setJoinError(e instanceof Error ? e.message
              : 'Could not join. Please try again.');
          } finally { setJoinBusy(false); }
        })()} />
      <TextLink title="Not for me, clear this"
        onPress={() => setPendingSignup({})} />
    </Card>
  ) : null;
  const partyJoinHidden = Math.max(0,
    (coord?.totals.party_join_pending ?? 0) - partyJoinShown);
  return (
    <Screen onRefresh={() => void summary.reload()}
      refreshing={summary.refreshing}>
      <View style={styles.homeHeader}>
        <Text style={{ fontFamily: fonts.bold, fontSize: layout.eyebrow,
          letterSpacing: 1.1, textTransform: 'uppercase',
          color: colors.maroon, flex: 1 }}>
          {organizerView ? 'Organizer home' : 'Volunteer home'}
        </Text>
        <NotificationBell />
      </View>
      <Text style={{ fontFamily: fonts.bold, fontSize: layout.title,
        lineHeight: layout.title * 1.2, letterSpacing: -0.5,
        color: colors.text }}>
        Namaste{user?.name ? `, ${user.name.split(' ')[0]}` : ''}
      </Text>
      <Text style={{ fontFamily: fonts.regular, fontSize: layout.body,
        lineHeight: layout.body * 1.4, color: colors.muted }}>
        {organizerView
          ? 'Keeping every Signup covered.'
          : vol?.next_shift
            ? (vol.next_shift.role?.includes('delivery')
              && !vol.next_shift.role?.includes('cook')
              ? 'Your family is delivering this Sunday.'
              : 'Your family is hosting this Sunday.')
            : currentProgram
              ? `${currentProgram.brand_name ?? currentProgram.name} · keeping every Signup covered.`
              : 'Keeping every Signup covered.'}
      </Text>
      <View style={[styles.goldRule, { width: layout.goldRuleW }]} />
      {rolePrograms.length > 1 ? (
        <Button title="Switch group" variant="ghost"
          onPress={() => navigation.navigate('ProgramSelect')} />
      ) : null}
      {pendingJoinCard}
      <OnboardingResumeCard />
            {/* Setup below Organizer: it never competes with the work above. */}
            {!onboarding && (setupDismissed === false || needsFamilyName) && setupSteps.length ? (
              <Card>
                <Text style={typography.heading}>Finish setting up</Text>
                <Text style={typography.body}>
                  {needsFamilyName
                    ? 'Welcome to Annalakshmi. Add your real family '
                      + 'name (for example Sharma family) so thank-you '
                      + 'posts do not say My family. '
                    : user?.profile_setup_needed
                      ? 'Welcome back — your past service is already here. '
                      : 'Welcome to Annalakshmi. '}
                  To finish: {setupSteps.join(', then ')}.
                  {needsFamilyName ? '' : ' Skip any of it for now if you like.'}
                </Text>
                {needsFamilyName ? (
                  <Button title="Add your real family name"
                    onPress={() => navigation.navigate('FamilyProfile')} />
                ) : !hasFamily || (family.data
                    && (family.data.members?.length ?? 0) <= 1) ? (
                  <Button title="Add your family"
                    onPress={() => navigation.navigate('FamilyProfile')} />
                ) : null}
                {user?.profile_setup_needed && hasFamily ? (
                  <Button title="Confirm profile and permissions"
                    variant="secondary"
                    onPress={() => navigation.navigate('FamilyProfile')} />
                ) : null}
                {!needsFamilyName ? (
                  <Button title="Not now" variant="ghost"
                    onPress={() => {
                      setSetupDismissed(true);
                      void storage.setItemAsync(setupKey, '1');
                    }} />
                ) : null}
              </Card>
            ) : null}
      {summary.loading ? <Loading />
        : summary.error
          ? <ErrorState message={summary.error} onRetry={summary.reload} />
        : !data ? (
          <EmptyState title="Join Annalakshmi"
            message="Choose your group, or join Annalakshmi, to see your home."
            actionTitle="Join Annalakshmi"
            onAction={() => navigation.navigate('JoinProgram')} />
        ) : (
          <>
            {attentionCount > 0 ? (
              <Card>
                <Text style={typography.heading}>
                  Needs your attention ({attentionCount})
                </Text>
                {/* One line per job, each landing on the exact
                    section/queue where that job is done. */}
                {(coord?.shelters ?? [])
                  .filter((row) => row.queue.applications_pending > 0)
                  .map((row) => (
                    <AttentionLine key={`asks-${row.shelter.id}`}
                      onPress={() => navigation.navigate('ShelterManage',
                        { shelterId: row.shelter.id,
                          shelterName: row.shelter.name,
                          section: 'asks to serve' })}>
                      {row.queue.applications_pending}{' '}
                      {plural(row.queue.applications_pending,
                        'family', 'families')} asked to serve at{' '}
                      {row.shelter.name} and{' '}
                      {plural(row.queue.applications_pending,
                        'is', 'are')} waiting.
                    </AttentionLine>
                  ))}
                {!coord && sup ? sup.shelters
                  .filter((row) => row.queue.applications_pending > 0)
                  .map((row) => (
                    <AttentionLine key={`asks-${row.shelter.id}`}
                      onPress={() => navigation.navigate('ShelterManage',
                        { shelterId: row.shelter.id,
                          shelterName: row.shelter.name,
                          section: 'asks to serve' })}>
                      {row.queue.applications_pending}{' '}
                      {plural(row.queue.applications_pending,
                        'family', 'families')} asked to serve at{' '}
                      {row.shelter.name} and{' '}
                      {plural(row.queue.applications_pending,
                        'is', 'are')} waiting.
                    </AttentionLine>
                  )) : null}
                {(coord?.totals.ready_for_post
                  ?? sup?.pending.ready_for_post ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'RecognitionQueue', { tab: 'ready' })}>
                    {coord?.totals.ready_for_post
                      ?? sup?.pending.ready_for_post}{' '}
                    {plural(coord?.totals.ready_for_post
                      ?? sup?.pending.ready_for_post ?? 0,
                    'Signup', 'Signups')} ready to post.
                  </AttentionLine>
                ) : null}
                {(coord?.totals.waiting_for_pics
                  ?? sup?.pending.waiting_for_pics ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'RecognitionQueue', { tab: 'waiting' })}>
                    {coord?.totals.waiting_for_pics
                      ?? sup?.pending.waiting_for_pics}{' '}
                    {plural(coord?.totals.waiting_for_pics
                      ?? sup?.pending.waiting_for_pics ?? 0,
                    'Signup', 'Signups')} need pics or details.
                  </AttentionLine>
                ) : null}
                {(coord?.totals.recognition_pending
                  ?? (coord ? 0 : sup?.pending.recognition_drafts)
                  ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'RecognitionQueue', { tab: 'approve' })}>
                    {coord?.totals.recognition_pending
                      ?? sup?.pending.recognition_drafts} thank-you{' '}
                    {plural(coord?.totals.recognition_pending
                      ?? sup?.pending.recognition_drafts ?? 0,
                    'post', 'posts')} to approve.
                  </AttentionLine>
                ) : null}
                {(coord?.shelters ?? []).flatMap((row) => (
                  row.party_host_pending.items ?? [])
                  .filter((item) => item.pending_join_requests > 0)
                  .map((item) => ({ row, item })))
                  .map(({ item }) => (
                    <AttentionLine key={`party-${item.party_id}`}
                      onPress={() => navigation.navigate('PartyDetail',
                        { partyId: item.party_id })}>
                      {item.pending_join_requests}{' '}
                      {plural(item.pending_join_requests,
                        'family', 'families')} waiting for{' '}
                      {item.host_family_name} to reply — {item.title},{' '}
                      {formatDate(item.date)}.
                    </AttentionLine>
                  ))}
                {partyJoinHidden > 0 ? (
                  <AttentionLine onPress={() => sundays(
                    navigation, 'cook', 'together')}>
                    {partyJoinHidden} more{' '}
                    {plural(partyJoinHidden, 'family', 'families')}{' '}
                    waiting for a host family to reply.
                  </AttentionLine>
                ) : null}
                {!coord && sup && sup.pending.party_join_pending ? (
                  <AttentionLine onPress={() => sundays(
                    navigation, 'cook', 'together')}>
                    {sup.pending.party_join_pending}{' '}
                    {plural(sup.pending.party_join_pending,
                      'family', 'families')} waiting for a host family
                    to reply.
                  </AttentionLine>
                ) : null}
                {(att?.duplicate_reviews_open
                  ?? sup?.pending.duplicate_reviews_open ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'DuplicateReviews')}>
                    {att?.duplicate_reviews_open
                      ?? sup?.pending.duplicate_reviews_open} same phone
                    number{' '}
                    {plural(att?.duplicate_reviews_open
                      ?? sup?.pending.duplicate_reviews_open ?? 0,
                      'check', 'checks')} waiting for your decision.
                  </AttentionLine>
                ) : null}
                {(att?.needs_name ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'Volunteers', { filter: 'needs_name' })}>
                    {att!.needs_name}{' '}
                    {plural(att!.needs_name, 'family needs', 'families need')}{' '}
                    a real family name.
                  </AttentionLine>
                ) : null}
                {(att?.inactive ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'Volunteers', { filter: 'inactive' })}>
                    {att!.inactive}{' '}
                    {plural(att!.inactive, 'family has', 'families have')}{' '}
                    not served in a while.
                  </AttentionLine>
                ) : null}
                {(att?.unfilled_14d ?? 0) > 0 ? (
                  <AttentionLine onPress={() => sundays(
                    navigation, 'open')}>
                    {att!.unfilled_14d}{' '}
                    {plural(att!.unfilled_14d, 'Signup', 'Signups')} in
                    the next 14 days still need a family.
                  </AttentionLine>
                ) : null}
                {(att?.approved_unpublished ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'RecognitionQueue', { tab: 'approve' })}>
                    {att!.approved_unpublished} approved thank-you{' '}
                    {plural(att!.approved_unpublished, 'post', 'posts')}{' '}
                    not published yet.
                  </AttentionLine>
                ) : null}
                {(att?.claim_conflicts_open ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate(
                    'ClaimEvents')}>
                    {att!.claim_conflicts_open} matched{' '}
                    {plural(att!.claim_conflicts_open, 'record', 'records')}{' '}
                    to check.
                  </AttentionLine>
                ) : null}
              </Card>
            ) : null}
            {sup ? (
              <RelativeTiles layout={layout} tiles={[
                { value: sup.totals.shelters, label: 'shelters',
                  onPress: () => navigation.navigate('Tabs',
                    { screen: 'Manage' }) },
                { value: sup.totals.engaged_volunteers,
                  label: 'families serving',
                  onPress: () => navigation.navigate('Volunteers') },
                { value: sup.totals.meals_served_last_12m.toLocaleString(),
                  label: 'meals credited · 12 mo',
                  onPress: () => sundays(navigation, 'open') },
              ]} />
            ) : coord ? (
              <RelativeTiles layout={layout} tiles={[
                { value: coord.shelters.length, label: 'your shelters',
                  onPress: () => navigation.navigate('Tabs',
                    { screen: 'Manage' }) },
                { value: attentionCount, label: 'needs attention',
                  onPress: () => sundays(navigation, 'needs') },
                { value: coord.shelters.reduce(
                    (n, r) => n + r.upcoming_unfilled_count, 0),
                  label: 'Signups need a family',
                  onPress: () => sundays(navigation, 'open') },
              ]} />
            ) : null}
            {organizerView && (sup || coord) ? (
              <View style={[styles.heroActions, { gap: layout.gap }]}>
                <HeroAction layout={layout} title="Assign families"
                  variant="primary"
                  onPress={() => sundays(navigation, 'needs')} />
                <HeroAction layout={layout} title="Thank-you posts"
                  variant="secondary"
                  onPress={() => navigation.navigate(
                    'RecognitionQueue', { tab: 'ready' })} />
              </View>
            ) : null}
            {vol ? (
              <VolunteerSection vol={vol} reload={summary.reload}
                organizerView={organizerView}
                programSlug={slug}
                joinedShelterNames={joinedMappings.map(
                  (m) => m.shelter_name)}
                mainShelterName={mainMapping?.shelter_name}
                mainShelterId={mainMapping
                  ? String(mainMapping.shelter_id) : undefined} />
            ) : null}
            {coord || sup ? (
              <>
                {/* One shelter list (Kamal, Dec 25): the Shelters
                    attention list below; the coordinator list
                    only when there is no supervisor list. */}
                {!sup ? (<>
                <SectionTitle>Organizer</SectionTitle>
                <Text style={typography.small}>
                  Organizer — your shelters.
                </Text>
                </>) : null}
                {coord && !sup ? (
                  coord.shelters.length === 0
                    ? <EmptyState title="No shelter yet"
                        message="Ask an organizer to add your shelter, then Signups you organize appear here."
                        actionTitle="See Signups"
                        onAction={() => sundays(navigation, 'needs')} />
                    : coord.shelters.map((row) => (
                        <ShelterOrganizerCard key={row.shelter.id} row={row} />))
                ) : null}
                {sup ? <LeadOrganizerSection sup={sup} /> : null}
              </>
            ) : null}
            {!vol && !coord && !sup ? (
              <EmptyState title="Welcome"
                message={hasFamily
                  ? 'Join a shelter to serve there, or pick an open Signup yourself. Your family picks its main shelter for automatic Signup offers.'
                  : 'Add your family to volunteer.'}
                actionTitle={hasFamily ? 'Join a shelter' : 'Add your family'}
                onAction={() => navigation.navigate(
                  hasFamily ? 'MyShelters' : 'FamilyProfile')} />
            ) : null}
          </>
        )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  sectionTitleWrap: { marginTop: spacing.sm, gap: 4 },
  goldRule: { width: 36, height: 3, borderRadius: 2,
    backgroundColor: colors.goldBright },
  heroActions: { flexDirection: 'row', gap: spacing.sm },
  heroAction: { flex: 1 },
  accentRow: { alignItems: 'flex-start', gap: spacing.sm,
    borderLeftWidth: 4, borderLeftColor: colors.maroon,
    paddingLeft: spacing.sm, paddingVertical: 6, minHeight: 52 },
  accentRowTop: { flexDirection: 'row', alignItems: 'center',
    alignSelf: 'stretch', gap: spacing.sm },
  nextPill: { alignSelf: 'flex-start', borderRadius: radius.pill,
    backgroundColor: colors.goldBright },
  pressed: { opacity: 0.75 },
  homeHeader: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
  },
  cardLabel: { ...typography.sectionLabel, color: colors.maroon },
  rowBetween: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
  },
  flex: { flex: 1, minWidth: 0 },
  manageLink: { color: colors.purple, fontWeight: '700' },
  attention: { fontSize: 14, fontWeight: '600', color: colors.warning },
});
