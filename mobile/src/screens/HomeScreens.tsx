import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  HomeCoordinatorShelter, HomeShiftRef, HomeSummary,
  HomeSupervisorShelter, HomeVolunteer,
} from '../api/types';
import {
  Button, Card, Chip, confirmAction, EmptyState, ErrorState, IconLabel, ListRow, Loading,
  Notice, Screen,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { colors, radius, spacing, typography } from '../theme';
import { formatDate, formatTime, localTodayISO } from '../utils/format';
import { storage } from '../utils/storage';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();

/** Role-first Home (Kamal, Dec 20 2026).
 *
 * One scrolling home, sections ordered by what needs the person:
 * lead-organizer totals first, then a
 * "Needs your attention" strip when anything is pending, then the
 * volunteer's next service / history / Sundays ahead, then the
 * unified Organizer section (shelter scope, then lead scope). A person with
 * several roles sees each of their sections; nobody sees a section
 * for a role they do not hold in this program. No role tabs: the
 * pending-first order already puts the urgent role on top. */

function Stat({ value, label, sub }: {
  value: string | number; label: string; sub?: string;
}) {
  return (
    <View style={styles.stat}>
      <Text style={[styles.statValue, String(value).length > 10
        ? { fontSize: 14 } : String(value).length > 6 && { fontSize: 17 }]} numberOfLines={2}
        adjustsFontSizeToFit minimumFontScale={0.6}>{value}</Text>
      <Text style={styles.statLabel}>{label}</Text>
      {sub ? <Text style={styles.statSub}>{sub}</Text> : null}
    </View>
  );
}

function StatRow({ children }: { children: React.ReactNode }) {
  return <View style={styles.statRow}>{children}</View>;
}

function SectionTitle({ children }: { children: string }) {
  return <Text style={[typography.heading, styles.sectionTitle]}>{children}</Text>;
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
/** Same rule as Open Sundays: past Sundays, and today once the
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

function ShiftLine({ shift }: { shift: HomeShiftRef }) {
  return (
    <>
      <Text style={typography.heading}>
        {shift.shelter.name}
        {shift.is_today ? ' · Today' : ''}
      </Text>
      <Text style={typography.body}>
        {formatDate(shift.date)}
        {shift.start_time ? ` · ${formatTime(shift.start_time)}` : ''}
        {shift.role ? ` · ${roleLabel(shift.role)}` : ''}
        {shift.meals_needed ? ` · ${shift.meals_needed} meals` : ''}
      </Text>
      {shift.menu?.length
        ? <Text style={typography.small}>Menu: {shift.menu.join(', ')}</Text>
        : <Text style={typography.small}>Menu not chosen yet — tap Menu below to choose.</Text>}
      {shift.open_roles?.length
        ? <Chip label={openLabel(shift.open_roles)} /> : null}
    </>
  );
}

function VolunteerSection({ vol, reload }: {
  vol: HomeVolunteer; reload: () => void;
}) {
  const navigation = useNav();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const next = vol.next_shift;
  const requestReplacement = async () => {
    if (!next?.offer_id) return;
    const ok = await confirmAction('Find a substitute?',
      'We will ask another family to take this Sunday. Your family keeps it until a substitute confirms, so the shelter is never left without food.',
      'Find a substitute');
    if (!ok) return;
    setBusy(true); setError(undefined);
    try {
      await api.requestReplacement(next.offer_id);
      setNotice('We are looking for a substitute. You keep this Sunday until another family confirms they can take it.');
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not ask for a substitute.');
    } finally { setBusy(false); }
  };
  return (
    <>
      <SectionTitle>Your next service</SectionTitle>
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {next ? (
        <Card>
          <ShiftLine shift={next} />
          {next.replacement_requested
            ? <Chip label="Looking for a substitute" selected /> : null}
          {next.party_id ? (
            <Button title="Cook together: invite card" variant="secondary"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: next.party_id! })} />
          ) : null}
          <Button title="Menu for your Sunday" variant="secondary"
            onPress={() => navigation.navigate('MenuPartyCard', { shiftId: next.shift_id })} />
          {next.role?.includes('delivery') ? (
            <Button title="Delivery" variant="secondary"
              onPress={() => navigation.navigate('DeliveryRun')} />
          ) : null}
          {!next.replacement_requested ? (
            <Button title="Can't make it? Find a substitute"
              variant="ghost" loading={busy}
              onPress={() => void requestReplacement()} />
          ) : null}
        </Card>
      ) : (
        <EmptyState title="No Sunday assigned yet"
          message="When a Sunday is offered to your family it appears here and on WhatsApp. You can also ask for an open Sunday below, or cook together with another family." />
      )}
      {vol.pending_offers_count ? (
        <Card>
          <Text style={typography.heading}>
            {vol.pending_offers_count} {plural(vol.pending_offers_count, 'Sunday', 'Sundays')} for your family, waiting for your reply
          </Text>
          {vol.pending_offers.map((o) => (
            <Text key={o.shift_id} style={typography.body}>
              {formatDate(o.date)} · {o.shelter.name} · {roleLabel(o.role)}
            </Text>
          ))}
          <Button title="See the Sunday for your family"
            onPress={() => navigation.navigate('ShiftOffer')} />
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

      <SectionTitle>Your history</SectionTitle>
      <Card>
        <StatRow>
          <Stat value={vol.history.total_services} label="Services"
            sub={vol.history.pending_post_services
              ? `incl. ${vol.history.pending_post_services} ready/waiting to post`
              : `${vol.history.services_last_12m} in last 12 months`} />
          <Stat value={vol.history.meals_served} label="Meals served" />
          <Stat value={tierLabel(vol.history.award_tier)} label="Thank-you level"
            sub={vol.history.last_served
              ? `Last served ${formatDate(vol.history.last_served)}`
              : 'First service ahead'} />
        </StatRow>
        <Button title="My service history" variant="secondary"
          onPress={() => navigation.navigate('MyHistory')} />
      </Card>

      <SectionTitle>Sundays ahead</SectionTitle>
      <Card>
        {vol.future_signups.applications.length ? (
          <>
            <Text style={styles.cardLabel}>Sundays we asked for</Text>
            {vol.future_signups.applications.map((a) => (
              <Text key={a.application_id} style={typography.body}>
                {formatDate(a.date)} · {a.shelter.name} · {roleLabel(a.role)}
              </Text>
            ))}
          </>
        ) : null}
        {vol.future_signups.waitlist.map((w) => (
          <Text key={w.shelter_name} style={typography.body}>
            Waitlist: {w.shelter_name} · number {w.position} in line
          </Text>
        ))}
        {vol.future_signups.open_shifts.filter(
          (s) => stillOpenToAsk(s.date, s.start_time)).length ? (
          <>
            <Text style={styles.cardLabel}>Open Sundays — tap to see them</Text>
            {vol.future_signups.open_shifts
              .filter((s) => stillOpenToAsk(s.date, s.start_time))
              .map((s) => (
                <Pressable key={s.shift_id} accessibilityRole="button"
                  onPress={() => navigation.navigate('OpenShifts')}
                  style={styles.rowBetween}>
                  <Text style={[typography.body, styles.flex]}>
                    {formatDate(s.date)} · {s.shelter.name}
                    {s.open_roles?.length ? ` · ${openLabel(s.open_roles)}` : ''}
                  </Text>
                  <Text style={typography.body}>›</Text>
                </Pressable>
              ))}
          </>
        ) : (
          <Text style={typography.small}>
            No open Sundays in the next 8 weeks. Join a waitlist or cook
            together with another family to stay in the rotation.
          </Text>
        )}
        <Button title="Open Sundays — we can serve"
          onPress={() => navigation.navigate('OpenShifts')} />
        <Button title="Cook together" variant="secondary"
          onPress={() => navigation.navigate('CookingParties')} />
        <Button title="Join a shelter waitlist" variant="ghost"
          onPress={() => navigation.navigate('Waitlist')} />
      </Card>
      <SectionTitle>Offer to host / cook together</SectionTitle>
      <Card>
        {next?.party_id ? (
          <>
            <Text style={typography.body}>
              Your family is hosting the cooking for {formatDate(next.date)}.
              Invite other families to cook together at your home.
            </Text>
            <Button title="Open your cook-together invite"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: next.party_id! })} />
          </>
        ) : (
          <>
            <Text style={typography.body}>
              Hosting starts from a Sunday your family is cooking for: once
              a Sunday is yours, you can invite other families to cook
              together at your home. Pick an open Sunday, or join another
              family who is already hosting.
            </Text>
            <Button title="See open Sundays"
              onPress={() => navigation.navigate('OpenShifts')} />
            <Button title="Cook together with a host family" variant="secondary"
              onPress={() => navigation.navigate('CookingParties')} />
          </>
        )}
      </Card>
    </>
  );
}

function ShelterOrganizerCard({ row }: { row: HomeCoordinatorShelter }) {
  const navigation = useNav();
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const approve = async (id: string) => {
    setBusyId(id); setError(undefined);
    try {
      await api.approveRecognition(id);
      setNotice('Approved. It can now be published from Thank-you posts to approve.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not approve.');
    } finally { setBusyId(undefined); }
  };
  return (
    <Card>
      <Text style={typography.heading}>{row.shelter.name}</Text>
      <StatRow>
        <Stat value={row.served.families_served_last_12m}
          label="Families served" sub="last 12 months" />
        <Stat value={row.queue.queued_volunteers} label="Families in rotation"
          sub={`${row.queue.mapped_volunteers} regulars · ${row.queue.waitlist_waiting} on waitlist`} />
        <Stat value={row.served.meals_last_12m} label="Meals"
          sub="last 12 months" />
      </StatRow>
      {row.next_available_slot ? (
        <Pressable accessibilityRole="button"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: row.next_available_slot!.shift_id })}
          style={styles.rowBetween}>
          <Text style={[typography.body, styles.flex]}>
            Next open Sunday: {formatDate(row.next_available_slot.date)}
            {row.next_available_slot.open_roles?.length
              ? ` · ${openLabel(row.next_available_slot.open_roles)}` : ''}
            {row.upcoming_unfilled_count
              ? ` · ${row.upcoming_unfilled_count} ${plural(row.upcoming_unfilled_count, 'Sunday still needs', 'Sundays still need')} a family in the next 8 weeks` : ''}
          </Text>
          <Text style={typography.body}>›</Text>
        </Pressable>
      ) : (
        <Text style={typography.body}>
          All published Sundays have a family. Add more Sundays when ready.
        </Text>
      )}
      {row.queue.applications_pending ? (
        <Pressable accessibilityRole="button"
          onPress={() => navigation.navigate('ShelterManage',
            { shelterId: row.shelter.id, shelterName: row.shelter.name })}
          style={styles.rowBetween}>
          <Text style={[typography.body, styles.flex]}>
            {row.queue.applications_pending}{' '}
            {plural(row.queue.applications_pending, 'family', 'families')} asked
            to serve and {plural(row.queue.applications_pending, 'is', 'are')} waiting for your reply.
          </Text>
          <Text style={typography.body}>›</Text>
        </Pressable>
      ) : null}
      {row.party_host_pending.join_requests_pending
        || row.party_host_pending.parties_needing_menu ? (
        <Pressable accessibilityRole="button"
          onPress={() => navigation.navigate('ShelterManage',
            { shelterId: row.shelter.id, shelterName: row.shelter.name })}
          style={styles.rowBetween}>
          <Text style={[typography.body, styles.flex]}>
            Host families: {row.party_host_pending.join_requests_pending}{' '}
            {plural(row.party_host_pending.join_requests_pending, 'family', 'families')}{' '}
            waiting for a host family to reply
            {row.party_host_pending.parties_needing_menu
              ? ` · ${row.party_host_pending.parties_needing_menu} cook-together ${plural(row.party_host_pending.parties_needing_menu, 'Sunday', 'Sundays')} without a menu`
              : ''}.
          </Text>
          <Text style={typography.body}>›</Text>
        </Pressable>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {row.recognition_pending.length ? (
        <>
          <Text style={styles.cardLabel}>
            Thank-you posts to approve ({row.recognition_pending_count})
          </Text>
          {row.recognition_pending.map((p) => (
            <View key={p.id} style={styles.rowBetween}>
              <Text style={[typography.body, styles.flex]}>{p.title}</Text>
              <Pressable accessibilityRole="button" disabled={busyId === p.id}
                onPress={() => void approve(p.id)} style={styles.approveBtn}>
                <Text style={styles.approveText}>
                  {busyId === p.id ? 'Approving…' : 'Approve'}
                </Text>
              </Pressable>
            </View>
          ))}
        </>
      ) : null}
      <Button title={`Manage ${row.shelter.name}`} variant="secondary"
        onPress={() => navigation.navigate('ShelterManage',
          { shelterId: row.shelter.id, shelterName: row.shelter.name })} />
      {row.next_available_slot ? (
        <Button title="Assign a family to the next open Sunday" variant="secondary"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: row.next_available_slot!.shift_id })} />
      ) : null}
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
          {' · '}{row.filled_upcoming_count} of {row.upcoming_shifts} upcoming Sundays have a family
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
      </Card>
    </Pressable>
  );
}

function LeadOrganizerSection({ sup }: {
  sup: NonNullable<HomeSummary['supervisor']>;
}) {
  const navigation = useNav();
  const t = sup.totals;
  const opt = t.whatsapp_opt_in;
  return (
    <>
      <SectionTitle>Shelters</SectionTitle>
      {sup.shelters.length === 0
        ? <EmptyState title="No shelters yet"
            message="Add your first shelter to start scheduling Sundays." />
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
          {' · '}Posting: {sup.channels.posting_mode === 'live' ? 'live' : 'test mode'}
        </Text>
        <Text style={typography.small}>
          Agreed to WhatsApp messages: {opt.confirmed ?? 0} agreed ·{' '}
          {opt.attested ?? 0} confirmed by an organizer ·{' '}
          {opt.unknown ?? 0} not asked yet ·{' '}
          {opt.opted_out ?? 0} asked to stop ·{' '}
          {opt.manual_only ?? 0} only Sundays they pick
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
    isCoordinator, rolePrograms,
  } = useAuth();
  const slug = currentProgram?.slug;
  const summary = useAsync(
    () => (slug ? api.homeSummary(slug) : Promise.resolve(undefined)),
    [slug]);
  // Onboarding resume: AuthContext exposes no setup state, so derive
  // it from family + shelter membership. Dismissal is local only.
  const [setupDismissed, setSetupDismissed] = useState(false);
  const setupKey = `setup-dismissed:${user?.phone ?? 'anon'}`;
  useEffect(() => {
    let live = true;
    void storage.getItemAsync(setupKey).then((v) => {
      if (live && v === '1') setSetupDismissed(true);
    });
    return () => { live = false; };
  }, [setupKey]);
  const mappings = useAsync(
    () => (slug && isVolunteer
      ? api.myShelterMappings(slug) : Promise.resolve([])),
    [slug, isVolunteer]);
  const family = useAsync(
    () => (hasFamily ? api.myFamily() : Promise.resolve(undefined)),
    [hasFamily]);
  const joinedShelters = (mappings.data ?? [])
    .filter((m) => m.joined ?? m.is_active).length;
  const setupSteps: string[] = [];
  if (!hasFamily && (isVolunteer || (!isSupervisor && !isCoordinator))) {
    setupSteps.push('add your family');
  }
  if (hasFamily && family.data && !(family.data.members?.length)) {
    setupSteps.push('add your family members');
  }
  if (isVolunteer && mappings.data && joinedShelters === 0) {
    setupSteps.push('pick a shelter');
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
  const attentionCount = (coord?.totals.pending_actions ?? 0)
    + (vol?.pending_offers_count ?? 0)
    + (vol?.party_actions.join_requests_pending ?? 0)
    + (sup && !coord ? sup.pending.pending_actions : 0);
  return (
    <Screen>
      <Text style={typography.title}>
        Namaste{user?.name ? `, ${user.name}` : ''}
      </Text>
      {currentProgram ? (
        <Text style={typography.small}>
          {currentProgram.brand_name ?? currentProgram.name} ·{' '}
          {organizerLabel(currentProgram.roles, currentProgram.my_role)}
        </Text>
      ) : null}
      {rolePrograms.length > 1 ? (
        <Button title="Switch group" variant="ghost"
          onPress={() => navigation.navigate('ProgramSelect')} />
      ) : null}
      {summary.loading ? <Loading />
        : summary.error
          ? <ErrorState message={summary.error} onRetry={summary.reload} />
        : !data ? (
          <EmptyState title="Join Annalakshmi"
            message="Choose your group, or join Annalakshmi, to see your home." />
        ) : (
          <>
            {sup ? (
              <View style={styles.totalsCard}>
                <Text style={styles.totalsTitle}>Annalakshmi at a glance</Text>
                <StatRow>
                  <Stat value={sup.totals.engaged_volunteers}
                    label="Families serving"
                    sub={`of ${sup.totals.active_volunteers} families`} />
                  <Stat value={sup.totals.meals_served_last_12m}
                    label="Meals served" sub="last 12 months" />
                  <Stat value={sup.totals.services_last_12m}
                    label="Services" sub="last 12 months" />
                </StatRow>
                <Text style={styles.totalsSub}>
                  {sup.totals.meals_served_all_time} meals ·{' '}
                  {sup.totals.services_all_time} services all time ·{' '}
                  {sup.totals.shelters} shelters.
                </Text>
              </View>
            ) : null}
            {attentionCount > 0 ? (
              <Card>
                <Text style={typography.heading}>
                  Needs your attention ({attentionCount})
                </Text>
                {vol?.pending_offers_count ? (
                  <AttentionLine onPress={() => navigation.navigate('ShiftOffer')}>
                    {vol.pending_offers_count}{' '}
                    {plural(vol.pending_offers_count, 'Sunday', 'Sundays')} for
                    your family, waiting for your reply.
                  </AttentionLine>
                ) : null}
                {coord?.totals.applications_pending ? (
                  <AttentionLine onPress={() => navigation.navigate('ManageProgram')}>
                    {coord.totals.applications_pending}{' '}
                    {plural(coord.totals.applications_pending, 'family', 'families')}{' '}
                    asked to serve and{' '}
                    {plural(coord.totals.applications_pending, 'is', 'are')} waiting.
                  </AttentionLine>
                ) : null}
                {(coord?.totals.ready_for_post ?? sup?.pending.ready_for_post) ? (
                  <Pressable accessibilityRole="button"
                    onPress={() => navigation.navigate('RecognitionQueue')}>
                    <Text style={[typography.body, { fontWeight: '700' }]}>
                      {coord?.totals.ready_for_post
                        ?? sup?.pending.ready_for_post} Sunday
                      {(coord?.totals.ready_for_post
                        ?? sup?.pending.ready_for_post) === 1 ? '' : 's'} ready
                      for post — tap for caption, pics and copy ›
                    </Text>
                  </Pressable>
                ) : null}
                {(coord?.totals.waiting_for_pics
                  ?? sup?.pending.waiting_for_pics) ? (
                  <AttentionLine onPress={() => navigation.navigate('Roster')}>
                    {coord?.totals.waiting_for_pics
                      ?? sup?.pending.waiting_for_pics} Sunday
                    {(coord?.totals.waiting_for_pics
                      ?? sup?.pending.waiting_for_pics) === 1 ? '' : 's'}{' '}
                    waiting for pics from the host family.
                  </AttentionLine>
                ) : null}
                {coord?.totals.recognition_pending ? (
                  <AttentionLine onPress={() => navigation.navigate('RecognitionQueue')}>
                    {coord.totals.recognition_pending} thank-you{' '}
                    {plural(coord.totals.recognition_pending, 'post', 'posts')} to approve.
                  </AttentionLine>
                ) : null}
                {(coord?.totals.party_join_pending ?? 0)
                  + (vol?.party_actions.join_requests_pending ?? 0) > 0 ? (
                  <AttentionLine onPress={() => navigation.navigate('CookingParties')}>
                    {(coord?.totals.party_join_pending ?? 0)
                      + (vol?.party_actions.join_requests_pending ?? 0)}{' '}
                    {plural((coord?.totals.party_join_pending ?? 0)
                      + (vol?.party_actions.join_requests_pending ?? 0),
                    'family', 'families')} waiting for a host family to reply.
                  </AttentionLine>
                ) : null}
                {sup && !coord && sup.pending.pending_actions ? (
                  <AttentionLine onPress={() => navigation.navigate('ManageProgram')}>
                    {sup.pending.recognition_drafts} thank-you{' '}
                    {plural(sup.pending.recognition_drafts, 'post', 'posts')} to approve ·{' '}
                    {sup.pending.applications_pending}{' '}
                    {plural(sup.pending.applications_pending, 'family', 'families')} asked to serve ·{' '}
                    {sup.pending.duplicate_reviews_open} same phone number{' '}
                    {plural(sup.pending.duplicate_reviews_open, 'check', 'checks')}.
                  </AttentionLine>
                ) : null}
              </Card>
            ) : null}
            {!setupDismissed && setupSteps.length ? (
              <Card>
                <Text style={typography.heading}>Finish setting up</Text>
                <Text style={typography.body}>
                  {user?.profile_setup_needed
                    ? 'Welcome back — your past service is already here. '
                    : 'Welcome to Annalakshmi. '}
                  To finish: {setupSteps.join(', then ')}. Skip any of it for now if you like.
                </Text>
                {!hasFamily || (family.data && !(family.data.members?.length)) ? (
                  <Button title="Add your family"
                    onPress={() => navigation.navigate('FamilyProfile')} />
                ) : null}
                {user?.profile_setup_needed && hasFamily ? (
                  <Button title="Confirm profile and permissions"
                    variant="secondary"
                    onPress={() => navigation.navigate('FamilyProfile')} />
                ) : null}
                {isVolunteer && joinedShelters === 0 ? (
                  <Button title="Pick a shelter" variant="secondary"
                    onPress={() => navigation.navigate('MyShelters')} />
                ) : null}
                <Button title="Not now" variant="ghost"
                  onPress={() => {
                    setSetupDismissed(true);
                    void storage.setItemAsync(setupKey, '1');
                  }} />
              </Card>
            ) : null}
            {vol ? <VolunteerSection vol={vol} reload={summary.reload} /> : null}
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
                        message="An organizer will add your shelter here." />
                    : coord.shelters.map((row) => (
                        <ShelterOrganizerCard key={row.shelter.id} row={row} />))
                ) : null}
                {sup ? <LeadOrganizerSection sup={sup} /> : null}
              </>
            ) : null}
            {!vol && !coord && !sup ? (
              <EmptyState title="Welcome"
                message={hasFamily
                  ? 'Join a shelter to start being offered Sundays.'
                  : 'Add your family to volunteer, or ask an organizer about organizing a shelter.'} />
            ) : null}
            <Button title="Refresh" variant="ghost" onPress={summary.reload} />
          </>
        )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  sectionTitle: { marginTop: spacing.sm },
  cardLabel: {
    fontSize: 14, fontWeight: '700', color: colors.maroon,
    textTransform: 'uppercase', letterSpacing: 0.5,
  },
  statRow: { flexDirection: 'row', gap: spacing.sm, flexWrap: 'wrap' },
  stat: {
    flex: 1, minWidth: 96, backgroundColor: colors.cream,
    borderRadius: radius.md, padding: spacing.sm + 4,
    borderWidth: 1, borderColor: colors.border, gap: 2,
  },
  statValue: { fontSize: 26, fontWeight: '800', color: colors.purple },
  statLabel: { fontSize: 13, fontWeight: '700', color: colors.maroon },
  statSub: { fontSize: 12, color: colors.muted },
  totalsCard: {
    backgroundColor: colors.purple, borderRadius: radius.lg,
    padding: spacing.md, gap: spacing.sm,
  },
  totalsTitle: { fontSize: 20, fontWeight: '800', color: colors.goldLight },
  totalsSub: { fontSize: 13, color: '#EDE3F5' },
  rowBetween: {
    flexDirection: 'row', alignItems: 'center', gap: spacing.sm,
  },
  flex: { flex: 1 },
  approveBtn: {
    backgroundColor: colors.purple, borderRadius: radius.md,
    paddingVertical: 12, paddingHorizontal: spacing.md, minHeight: 48,
    justifyContent: 'center',
  },
  approveText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  attention: { fontSize: 14, fontWeight: '600', color: colors.warning },
});
