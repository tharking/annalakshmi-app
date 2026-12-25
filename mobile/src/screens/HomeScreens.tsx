import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  HomeCoordinatorShelter, HomeShiftRef, HomeSummary,
  HomeSupervisorShelter, HomeVolunteer,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, Eyebrow,
  HeroCard, heroText, IconLabel, Loading, Notice, Screen, StatTiles,
  TextLink, WidgetCard,
} from '../components/ui';
import {
  AutoSchedulingStatusCard, lastSuccessfulCookingPartyDate, mainShelterOf,
} from '../components/guardrails';
import { NotificationBell } from '../components/NotificationBell';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { colors, spacing, typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { storage } from '../utils/storage';
import { isPlaceholderFamilyName } from '../utils/displayName';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();
/** Every Signup-shaped link lands in the one Signups list, preset. */
const sundays = (navigation: Nav, filter: 'needs' | 'mine' | 'open' | 'cook',
  role?: 'cook' | 'delivery' | 'together', shelterId?: string) =>
  navigation.navigate('Tabs',
    { screen: 'Shifts', params: { filter, role, shelterId, resetAt: Date.now() } });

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
  return (
    <View style={styles.sectionTitleWrap}>
      <Text style={typography.heading}>{children}</Text>
      <View style={styles.goldRule} />
    </View>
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
/** Two levels only: Organizer (supervisor/coordinator/admin) or Volunteer. */
const organizerLabel = (roles?: string[] | null, myRole?: string | null) => {
  const all = roles?.length ? roles : (myRole ? [myRole] : []);
  const labels: string[] = [];
  if (all.some((r) => ['admin', 'supervisor', 'coordinator'].includes(r))) {
    labels.push('Organizer');
  }
  if (all.includes('volunteer')) labels.push('Volunteer');
  return labels.join(' · ') || 'Volunteer';
};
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

function ShiftLine({ shift, light }: { shift: HomeShiftRef; light?: boolean }) {
  return (
    <>
      <Text style={light ? heroText.title : typography.heading}>
        {[shift.shelter.name, ...(shift.linked_shifts ?? []).map((g) => g.name)].join(' + ')}
        {shift.is_today ? ' · Today' : ''}
      </Text>
      <Text style={light ? heroText.body : typography.body}>
        {formatDate(shift.date)}
        {shift.start_time ? ` · ${formatTime(shift.start_time)}` : ''}
        {shift.role ? ` · ${roleLabel(shift.role)}` : ''}
        {shift.total_meals && shift.linked_shifts?.length ? ` · ${shift.total_meals} meals total` : shift.meals_needed ? ` · ${shift.meals_needed} meals` : ''}
      </Text>
      {shift.menu?.length
        ? <Text style={light ? heroText.small : typography.small}>Menu: {shift.menu.join(', ')}</Text>
        : <Text style={light ? heroText.small : typography.small}>Menu not chosen yet — tap Menu below to choose.</Text>}
      {shift.open_roles?.length
        ? <Chip label={openLabel(shift.open_roles)} /> : null}
    </>
  );
}

function VolunteerSection({ vol, reload, joinedShelterNames,
  mainShelterName, programSlug }: {
  vol: HomeVolunteer; reload: () => void;
  joinedShelterNames: string[]; mainShelterName?: string;
  programSlug?: string;
}) {
  const navigation = useNav();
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
      {(vol.waiting_for_pics_items ?? []).filter((w) => String(w.date) <= localTodayISO()).map((w) => (
        <Card key={w.shift_id}>
          <Text style={typography.heading}>Waiting for your pics</Text>
          <Text style={typography.body}>
            {formatDate(w.date)} · {w.shelter_name}
            {w.total_meals ? ` · ${w.total_meals} meals` : ''}
            {w.photo_count
              ? ` · ${w.photo_count} pic${w.photo_count === 1 ? '' : 's'} added`
              : ' · no pics yet'}
          </Text>
          <Text style={typography.small}>
            Add 2 to 4 pics, then confirm who attended and the meal
            so we can make your thank-you post.
          </Text>
          <Button title="Upload pics"
            onPress={() => navigation.navigate('PhotoUpload',
              { shiftId: w.shift_id })} />
          <TextLink title="Confirm details in Signups"
            onPress={() => sundays(navigation, 'needs', undefined,
              w.shelter_id)} />
        </Card>
      ))}
      {vol.pending_offers_count ? (
        <Card>
          <Text style={typography.heading}>
            {vol.pending_offers_count} {plural(vol.pending_offers_count, 'Signup', 'Signups')} for your family, waiting for your reply
          </Text>
          {vol.pending_offers.map((o) => (
            <Text key={o.shift_id} style={typography.body}>
              {formatDate(o.date)} · {o.shelter.name} · {roleLabel(o.role)}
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

      <SectionTitle>Your next service</SectionTitle>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {next ? (
        <>
          <HeroCard>
            <Text style={heroText.label}>Next Signup · {formatDate(next.date)}</Text>
            <ShiftLine shift={next} light />
            {next.replacement_requested
              ? <Chip label="Looking for a substitute" /> : null}
            <View style={styles.heroActions}>
              <View style={styles.heroAction}>
                <Button title="Menu" variant="gold" icon="restaurant"
                  onPress={() => navigation.navigate('MenuPartyCard', { shiftId: next.shift_id })} />
              </View>
              {next.party_id ? (
                <View style={styles.heroAction}>
                  <Button title="Invite card" variant="light" icon="people"
                    onPress={() => navigation.navigate('PartyDetail',
                      { partyId: next.party_id! })} />
                </View>
              ) : next.role?.includes('delivery') ? (
                <View style={styles.heroAction}>
                  <Button title="Delivery" variant="light" icon="car"
                    onPress={() => sundays(navigation, 'mine', 'delivery')} />
                </View>
              ) : (
                <View style={styles.heroAction}>
                  <Button title="View Signup" variant="light" icon="calendar"
                    onPress={() => sundays(navigation, 'mine')} />
                </View>
              )}
            </View>
          </HeroCard>
          <SectionTitle>Coming up</SectionTitle>
          <WidgetCard icon="restaurant" title="Menu planning"
            body={next.menu?.length ? next.menu.join(', ')
              : 'No menu chosen yet. Pick one so supplies scale to your meals.'}
            pill={next.menu?.length ? 'Confirmed' : 'Needs attention'}
            onPress={() => navigation.navigate('MenuPartyCard',
              { shiftId: next.shift_id })} />
          <WidgetCard icon={next.role?.includes('delivery') ? 'car' : 'home'}
            title={next.role?.includes('delivery')
              ? 'Your delivery' : 'Hosting at home'}
            body={next.open_roles?.length
              ? `${openLabel(next.open_roles)} for ${next.shelter.name}.`
              : `${roleLabel(next.role) || 'Serving'} for ${next.shelter.name} on ${formatDate(next.date)}.`}
            pill={next.open_roles?.length ? 'Needs a family' : 'Confirmed'}
            onPress={() => sundays(navigation, 'mine')} />
          {!next.replacement_requested ? (
            <Button title="Can't make it? Find a substitute"
              variant="ghost" loading={busy}
              onPress={() => void requestReplacement()} />
          ) : null}
        </>
      ) : (
        <EmptyState title="No Signup assigned yet"
          message="When a Signup is offered to your family it appears here and on WhatsApp. Ask for an open Signup, or cook together with another family."
          actionTitle="See open Signups"
          onAction={() => sundays(navigation, 'open')} />
      )}
      <SectionTitle>Signups ahead</SectionTitle>
      <Card>
        {vol.future_signups.applications.length ? (
          <>
            <Text style={styles.cardLabel}>Signups we asked for</Text>
            {vol.future_signups.applications.map((a) => (
              <Text key={a.application_id} style={typography.body}>
                {formatDate(a.date)} · {a.shelter.name} · {roleLabel(a.role)}
              </Text>
            ))}
          </>
        ) : null}
        {vol.future_signups.open_shifts.filter(
          (s) => stillOpenToAsk(s.date, s.start_time)).length ? (
          <>
            <Text style={styles.cardLabel}>Open Signups — tap to see them</Text>
            {vol.future_signups.open_shifts
              .filter((s) => stillOpenToAsk(s.date, s.start_time))
              .map((s) => (
                <Pressable key={s.shift_id} accessibilityRole="button"
                  accessibilityLabel={`${formatDate(s.date)}, ${s.shelter.name}${s.open_roles?.length ? `, ${openLabel(s.open_roles)}` : ''}`}
                  onPress={() => sundays(navigation, 'open', undefined, s.shelter.id)}
                  style={styles.accentRow}>
                  <View style={styles.accentRowTop}>
                    <View style={styles.flex}>
                      <Text style={typography.small}>{formatDate(s.date)}</Text>
                      <Text style={typography.bodyStrong}>{s.shelter.name}</Text>
                    </View>
                    <Text style={typography.body}>›</Text>
                  </View>
                  {s.open_roles?.length
                    ? <Chip label={openLabel(s.open_roles)} /> : null}
                </Pressable>
              ))}
          </>
        ) : (
          <Text style={typography.small}>
            No open Signups in the next 8 weeks. Cook together
            with another family, or check back when new Signups open.
          </Text>
        )}
        <Button title="See Signups — open, mine, cook together"
          variant={vol.pending_offers_count || !vol.next_shift ? 'secondary' : 'primary'}
          onPress={() => sundays(navigation, 'open')} />
        <TextLink title="Cook together Signups"
          onPress={() => sundays(navigation, 'cook', 'together')} />
        <Text style={typography.small}>
          Hosting starts from a Signup your family is cooking for:
          once it is yours, invite other families to cook together
          from Your next service above.
        </Text>
      </Card>
      <AutoSchedulingStatusCard
        info={vol.auto_scheduling}
        mainShelterName={mainShelterName
          ?? mainShelterOf(vol.auto_scheduling).name}
        joinedShelterNames={joinedShelterNames}
        lastCookingPartyDate={lastSuccessfulCookingPartyDate({
          fallback: vol.auto_scheduling
            ?.last_successful_cooking_party_date
            ?? vol.history.last_served,
        })}
        programSlug={programSlug} onChanged={reload}
        onJoinShelter={() => navigation.navigate('MyShelters')} collapsed />
      <SectionTitle>Your history</SectionTitle>
      <WidgetCard icon="heart" tone="maroon" title="Your family's seva"
        body={`${vol.history.total_services} ${plural(vol.history.total_services, 'service', 'services')} · ${vol.history.meals_served} meals served${vol.history.last_served ? ` · last served ${formatDate(vol.history.last_served)}` : ''}`}
        pill={vol.history.award_tier && vol.history.award_tier !== 'none'
          ? `${tierLabel(vol.history.award_tier)} level` : undefined}
        onPress={() => navigation.navigate('MyHistory')} />
      <StatTiles tiles={[
        { value: vol.history.services_last_12m, label: 'Services (12 mo)',
          onPress: () => navigation.navigate('MyHistory') },
        { value: vol.history.meals_served, label: 'Meals served',
          onPress: () => navigation.navigate('MyHistory') },
        { value: vol.history.pending_post_services ?? 0,
          label: 'Thank-you posts waiting' },
      ]} />
      <WidgetCard icon="notifications" tone="purple" title="A gentle reminder"
        body={(vol.waiting_for_pics_items ?? []).length
          ? 'Share party photos after cooking so we can thank your family.'
          : vol.pending_offers_count
            ? 'A Signup offer is waiting for your reply in Signups.'
            : 'WhatsApp reminders only when they matter. Turn them on or off in Profile.'}
        onPress={() => navigation.navigate('Tabs', { screen: 'Profile' })} />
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
        {row.served.meals_last_12m} meals (last 12 months) ·{' '}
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
  return (
    <Pressable accessibilityRole="button"
      onPress={() => navigation.navigate('ShelterManage',
        { shelterId: row.shelter.id, shelterName: row.shelter.name })}>
      <Card>
        <View style={styles.rowBetween}>
          <Text style={[typography.heading, styles.flex]}>{row.shelter.name}</Text>
          {row.attention.length
            ? <Chip label="Needs attention" /> : <Chip label="On track" selected />}
        </View>
        <Text style={typography.body}>
          Next service: {row.next_service_date
            ? formatDate(row.next_service_date) : 'none published'}
          {' · '}{row.filled_upcoming_count} of {row.upcoming_shifts} upcoming Signups have a family
          {row.upcoming_unfilled_count
            ? ` · ${row.upcoming_unfilled_count} unfilled` : ''}
        </Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 14 }}>
          <IconLabel icon="people" label={`${row.coordinators.length} organizers`} />
          <IconLabel icon="refresh" label={`${row.queue.queued_volunteers} in rotation`} />
          <IconLabel icon="restaurant" label={`${row.served.meals_last_12m} meals / 12 mo`} />
        </View>
        {row.attention.map((a) => (
          <View key={a} style={styles.rowBetween}>
            <Text style={[styles.attention, styles.flex]}>{a}</Text>
            <Text style={styles.attention}>›</Text>
          </View>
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
      <SectionTitle>Accounts</SectionTitle>
      <Card>
        <Text style={typography.body}>
          WhatsApp: {sup.channels.whatsapp_enabled
            ? `on${sup.channels.whatsapp_display_number
              ? ` (${sup.channels.whatsapp_display_number})` : ''}`
            : 'not connected'}
          {' · '}Facebook: {sup.channels.facebook_enabled
            ? sup.channels.facebook_handle || 'on' : 'not connected'}
          {' · '}Instagram: {sup.channels.instagram_enabled
            ? sup.channels.instagram_handle || 'on' : 'not connected'}
          {' · '}Posting: {sup.channels.posting_mode === 'live' ? 'live' : 'preview mode'}
        </Text>
      </Card>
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
  const {
    currentProgram, user, hasFamily, isVolunteer, isSupervisor,
    isCoordinator, rolePrograms, pendingSignup, setPendingSignup,
    markJoinedOptimistic, refreshSession,
  } = useAuth();
  const [joinBusy, setJoinBusy] = useState(false);
  const [joinError, setJoinError] = useState<string | undefined>();
  const slug = currentProgram?.slug;
  const summary = useAsync(
    () => (slug ? api.homeSummary(slug) : Promise.resolve(undefined)),
    [slug]);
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
  const sup = data?.supervisor;
  const coord = data?.coordinator;
  const vol = data?.volunteer;
  // Organizer attention only: volunteer offers / party joins have
  // their own cards below, so they are not repeated here.
  const att = data?.attention;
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
    <Screen>
      <Eyebrow>{organizerLabel(currentProgram?.roles,
        currentProgram?.my_role).includes('Organizer')
        ? 'Organizer home' : 'Volunteer home'}</Eyebrow>
      <View style={styles.homeHeader}>
        <Text style={[typography.largeTitle, styles.flex]}>
          Namaste{user?.name ? `, ${user.name}` : ''}
        </Text>
        <NotificationBell />
      </View>
      <Text style={typography.small}>
        {vol?.next_shift
          ? `Your family is ${roleLabel(vol.next_shift.role).toLowerCase() || 'serving'} on ${formatDate(vol.next_shift.date)} for ${vol.next_shift.shelter.name}.`
          : currentProgram
            ? `${currentProgram.brand_name ?? currentProgram.name} · keeping every Signup covered.`
            : 'Keeping every Signup covered.'}
      </Text>
      <View style={styles.goldRule} />
      {rolePrograms.length > 1 ? (
        <Button title="Switch group" variant="ghost"
          onPress={() => navigation.navigate('ProgramSelect')} />
      ) : null}
      {pendingJoinCard}
            {/* Setup below Organizer: it never competes with the work above. */}
            {(setupDismissed === false || needsFamilyName) && setupSteps.length ? (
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
                    'Signup', 'Signups')} waiting for pics.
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
            {vol ? (
              <VolunteerSection vol={vol} reload={summary.reload}
                programSlug={slug}
                joinedShelterNames={joinedMappings.map(
                  (m) => m.shelter_name)}
                mainShelterName={mainMapping?.shelter_name} />
            ) : null}
            {coord || sup ? (
              <>
                <SectionTitle>Organizer</SectionTitle>
                <Text style={typography.small}>
                  {sup ? 'Organizer — all shelters.'
                    : 'Organizer — your shelters.'}
                </Text>
                {coord ? (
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
            {sup ? (
              <>
                <SectionTitle>Annalakshmi at a glance</SectionTitle>
                <StatTiles tiles={[
                  { value: sup.totals.shelters, label: 'Shelters',
                    onPress: () => navigation.navigate('Tabs',
                      { screen: 'Manage' }) },
                  { value: sup.totals.engaged_volunteers,
                    label: 'Families serving',
                    onPress: () => navigation.navigate('Volunteers') },
                  { value: sup.totals.meals_served_last_12m,
                    label: 'Meals (12 mo)',
                    onPress: () => sundays(navigation, 'open') },
                ]} />
                <Text style={typography.small}>
                  {sup.totals.engaged_volunteers} of{' '}
                  {sup.totals.active_volunteers} families serving ·{' '}
                  {sup.totals.services_last_12m} services (last 12 months) ·{' '}
                  {sup.totals.meals_served_all_time} meals ·{' '}
                  {sup.totals.services_all_time} services all time.
                </Text>
              </>
            ) : coord ? (
              <StatTiles tiles={[
                { value: coord.shelters.length, label: 'Your shelters',
                  onPress: () => navigation.navigate('Tabs',
                    { screen: 'Manage' }) },
                { value: attentionCount, label: 'Needs attention',
                  onPress: () => sundays(navigation, 'needs') },
                { value: coord.shelters.reduce(
                    (n, r) => n + r.upcoming_unfilled_count, 0),
                  label: 'Signups need a family',
                  onPress: () => sundays(navigation, 'open') },
              ]} />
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
            <Button title="Refresh" variant="ghost" onPress={summary.reload} />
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
