import React, { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { api } from '../api/client';
import type {
  HomeCoordinatorShelter, HomeShiftRef, HomeSummary,
  HomeSupervisorShelter, HomeVolunteer,
} from '../api/types';
import {
  Button, Card, Chip, EmptyState, ErrorState, Loading, LogoHeader,
  Notice, Screen,
} from '../components/ui';
import { roleSummary, useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import type { MainStackParamList } from '../navigation/types';
import { colors, radius, spacing, typography } from '../theme';
import { formatDate, formatTime } from '../utils/format';
import { ProgramSwitcher } from './ProgramScreens';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const useNav = () => useNavigation<Nav>();

/** Role-first Home (Kamal, Dec 20 2026).
 *
 * One scrolling home, sections ordered by what needs the person:
 * supervisor totals first (program health at a glance), then a
 * "Needs your attention" strip when anything is pending, then the
 * volunteer's next shift / history / future signups, coordinator
 * shelter queues, and supervisor shelter cards. A person with
 * several roles sees each of their sections; nobody sees a section
 * for a role they do not hold in this program. No role tabs: the
 * pending-first order already puts the urgent role on top. */

function Stat({ value, label, sub }: {
  value: string | number; label: string; sub?: string;
}) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statValue} numberOfLines={1}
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

const roleLabel = (role?: string | null) => (
  role === 'cook' ? 'Cook / host'
    : role === 'delivery' ? 'Delivery'
    : role === 'cook_delivery' ? 'Cook + delivery' : role ?? '');
const openLabel = (roles?: string[]) => (roles ?? [])
  .map((r) => (r === 'cook' ? 'cook needed' : 'delivery needed')).join(' · ');
const tierLabel = (tier?: string | null) => (
  tier ? `${tier[0].toUpperCase()}${tier.slice(1)}` : 'No award yet');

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
        : <Text style={typography.small}>Menu to be chosen with your coordinator.</Text>}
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
    setBusy(true); setError(undefined);
    try {
      await api.requestReplacement(next.offer_id);
      setNotice('Replacement requested. You stay assigned until another family claims and the swap is confirmed.');
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not request a replacement.');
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
            ? <Chip label="Replacement requested" selected /> : null}
          {next.party_id ? (
            <Button title="Cooking party invite card" variant="secondary"
              onPress={() => navigation.navigate('PartyDetail',
                { partyId: next.party_id! })} />
          ) : null}
          <Button title="Menu / party card" variant="secondary"
            onPress={() => navigation.navigate('MenuPartyCard')} />
          {next.role?.includes('delivery') ? (
            <Button title="Delivery run" variant="secondary"
              onPress={() => navigation.navigate('DeliveryRun')} />
          ) : null}
          {!next.replacement_requested ? (
            <Button title="Can't make it? Request a replacement"
              variant="ghost" loading={busy}
              onPress={() => void requestReplacement()} />
          ) : null}
        </Card>
      ) : (
        <EmptyState title="No shift assigned yet"
          message="Offers arrive here and on WhatsApp. You can also apply for an open Sunday below or join a cooking party." />
      )}
      {vol.pending_offers_count ? (
        <Card>
          <Text style={typography.heading}>
            {vol.pending_offers_count} offer{vol.pending_offers_count > 1 ? 's' : ''} waiting for your reply
          </Text>
          {vol.pending_offers.map((o) => (
            <Text key={o.shift_id} style={typography.body}>
              {formatDate(o.date)} · {o.shelter.name} · {roleLabel(o.role)}
            </Text>
          ))}
          <Button title="Review offers"
            onPress={() => navigation.navigate('ShiftOffer')} />
        </Card>
      ) : null}
      {vol.party_actions.join_requests_pending ? (
        <Card>
          <Text style={typography.heading}>Your cooking party</Text>
          <Text style={typography.body}>
            {vol.party_actions.join_requests_pending} join request(s) waiting
            for your approval as host.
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
            sub={`${vol.history.services_last_12m} in last 12 months`} />
          <Stat value={vol.history.meals_served} label="Meals served" />
          <Stat value={tierLabel(vol.history.award_tier)} label="Award tier"
            sub={vol.history.last_served
              ? `Last served ${formatDate(vol.history.last_served)}`
              : 'First service ahead'} />
        </StatRow>
        <Button title="My service history" variant="secondary"
          onPress={() => navigation.navigate('MyHistory')} />
      </Card>

      <SectionTitle>Future signups</SectionTitle>
      <Card>
        {vol.future_signups.applications.length ? (
          <>
            <Text style={styles.cardLabel}>Applications awaiting coordinator</Text>
            {vol.future_signups.applications.map((a) => (
              <Text key={a.application_id} style={typography.body}>
                {formatDate(a.date)} · {a.shelter.name} · {roleLabel(a.role)}
              </Text>
            ))}
          </>
        ) : null}
        {vol.future_signups.waitlist.map((w) => (
          <Text key={w.shelter_name} style={typography.body}>
            Waitlist: {w.shelter_name} · position {w.position}
          </Text>
        ))}
        {vol.future_signups.open_shifts.length ? (
          <>
            <Text style={styles.cardLabel}>Open Sundays you can apply for</Text>
            {vol.future_signups.open_shifts.map((s) => (
              <View key={s.shift_id} style={styles.rowBetween}>
                <Text style={[typography.body, styles.flex]}>
                  {formatDate(s.date)} · {s.shelter.name}
                  {s.open_roles?.length ? ` · ${openLabel(s.open_roles)}` : ''}
                </Text>
              </View>
            ))}
          </>
        ) : (
          <Text style={typography.small}>
            No open Sundays in the next 8 weeks. Join a waitlist or a
            cooking party to stay in the rotation.
          </Text>
        )}
        <Button title="Open shifts — apply"
          onPress={() => navigation.navigate('OpenShifts')} />
        <Button title="Cooking parties" variant="secondary"
          onPress={() => navigation.navigate('CookingParties')} />
        <Button title="Waitlist" variant="secondary"
          onPress={() => navigation.navigate('Waitlist')} />
      </Card>
    </>
  );
}

function CoordinatorShelterCard({ row }: { row: HomeCoordinatorShelter }) {
  const navigation = useNav();
  const [busyId, setBusyId] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const approve = async (id: string) => {
    setBusyId(id); setError(undefined);
    try {
      await api.approveRecognition(id);
      setNotice('Approved. It can now be published from the recognition queue.');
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
        <Stat value={row.queue.queued_volunteers} label="Queued volunteers"
          sub={`${row.queue.mapped_volunteers} mapped · ${row.queue.waitlist_waiting} waitlist`} />
        <Stat value={row.served.meals_last_12m} label="Meals"
          sub="last 12 months" />
      </StatRow>
      {row.next_available_slot ? (
        <Text style={typography.body}>
          Next available slot: {formatDate(row.next_available_slot.date)}
          {row.next_available_slot.open_roles?.length
            ? ` · ${openLabel(row.next_available_slot.open_roles)}` : ''}
          {row.upcoming_unfilled_count > 1
            ? ` · ${row.upcoming_unfilled_count} unfilled in next 8 weeks` : ''}
        </Text>
      ) : (
        <Text style={typography.body}>
          All published Sundays are filled. Publish more shifts when ready.
        </Text>
      )}
      {row.queue.applications_pending ? (
        <Text style={typography.body}>
          {row.queue.applications_pending} shift application(s) pending your review.
        </Text>
      ) : null}
      {row.party_host_pending.join_requests_pending
        || row.party_host_pending.parties_needing_menu ? (
        <Text style={typography.body}>
          Party hosts: {row.party_host_pending.join_requests_pending} join
          request(s) awaiting hosts
          {row.party_host_pending.parties_needing_menu
            ? ` · ${row.party_host_pending.parties_needing_menu} party(ies) without a menu`
            : ''}.
        </Text>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {row.recognition_pending.length ? (
        <>
          <Text style={styles.cardLabel}>
            Recognition posts pending approval ({row.recognition_pending_count})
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
        <Button title="Assign next available slot" variant="secondary"
          onPress={() => navigation.navigate('ShiftManage',
            { shiftId: row.next_available_slot!.shift_id })} />
      ) : null}
    </Card>
  );
}

function SupervisorShelterCard({ row }: { row: HomeSupervisorShelter }) {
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
          {' · '}{row.filled_upcoming_count}/{row.upcoming_shifts} upcoming filled
        </Text>
        <Text style={typography.small}>
          Coordinator: {row.coordinators.length
            ? row.coordinators.join(', ') : 'none assigned'}
          {' · '}Queued {row.queue.queued_volunteers}
          {' · '}Served {row.served.families_served_last_12m} families
          {' · '}{row.served.meals_last_12m} meals (12 mo)
          {' · '}{row.meals_all_time} all time
        </Text>
        {row.attention.map((a) => (
          <Text key={a} style={styles.attention}>{a}</Text>
        ))}
      </Card>
    </Pressable>
  );
}

function SupervisorSection({ sup }: {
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
            <SupervisorShelterCard key={row.shelter.id} row={row} />))}
      <SectionTitle>Program health</SectionTitle>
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
          {' · '}Posting: {sup.channels.posting_mode === 'live' ? 'live' : 'dry run'}
        </Text>
        <Text style={typography.small}>
          Volunteer WhatsApp opt-in: {opt.confirmed ?? 0} confirmed ·{' '}
          {opt.attested ?? 0} attested · {opt.unknown ?? 0} unknown ·{' '}
          {opt.opted_out ?? 0} opted out · {opt.manual_only ?? 0} manual only
        </Text>
        <Button title="WhatsApp / Facebook / Instagram settings"
          variant="secondary"
          onPress={() => navigation.navigate('ChannelSettings')} />
        <Button title="Program roster" variant="secondary"
          onPress={() => navigation.navigate('Roster')} />
        <Button title="Volunteers" variant="secondary"
          onPress={() => navigation.navigate('Volunteers')} />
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
  const { currentProgram, user, hasFamily } = useAuth();
  const slug = currentProgram?.slug;
  const summary = useAsync(
    () => (slug ? api.homeSummary(slug) : Promise.resolve(undefined)),
    [slug]);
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
      <LogoHeader compact />
      <ProgramSwitcher />
      <Text style={typography.title}>
        Namaste{user?.name ? `, ${user.name}` : ''}
      </Text>
      {currentProgram ? (
        <Text style={typography.small}>
          {currentProgram.brand_name ?? currentProgram.name} ·{' '}
          {roleSummary(currentProgram)}
        </Text>
      ) : null}
      {summary.loading ? <Loading />
        : summary.error
          ? <ErrorState message={summary.error} onRetry={summary.reload} />
        : !data ? (
          <EmptyState title="Pick a program"
            message="Choose or join a program to see your home." />
        ) : (
          <>
            {sup ? (
              <View style={styles.totalsCard}>
                <Text style={styles.totalsTitle}>Program at a glance</Text>
                <StatRow>
                  <Stat value={sup.totals.engaged_volunteers}
                    label="Engaged volunteers"
                    sub={`of ${sup.totals.active_volunteers} active`} />
                  <Stat value={sup.totals.meals_served_last_12m}
                    label="Meals served" sub="last 12 months" />
                  <Stat value={sup.totals.services_last_12m}
                    label="Services" sub="last 12 months" />
                </StatRow>
                <Text style={styles.totalsSub}>
                  {sup.totals.meals_served_all_time} meals ·{' '}
                  {sup.totals.services_all_time} services all time ·{' '}
                  {sup.totals.shelters} shelters. Engaged ={' '}
                  {sup.totals.engaged_definition}
                </Text>
              </View>
            ) : null}
            {attentionCount > 0 ? (
              <Card>
                <Text style={typography.heading}>
                  Needs your attention ({attentionCount})
                </Text>
                {vol?.pending_offers_count ? (
                  <Text style={typography.body}>
                    {vol.pending_offers_count} shift offer(s) waiting for your reply.
                  </Text>
                ) : null}
                {coord?.totals.applications_pending ? (
                  <Text style={typography.body}>
                    {coord.totals.applications_pending} shift application(s) to review.
                  </Text>
                ) : null}
                {coord?.totals.recognition_pending ? (
                  <Text style={typography.body}>
                    {coord.totals.recognition_pending} recognition post(s) pending approval.
                  </Text>
                ) : null}
                {(coord?.totals.party_join_pending ?? 0)
                  + (vol?.party_actions.join_requests_pending ?? 0) > 0 ? (
                  <Text style={typography.body}>
                    {(coord?.totals.party_join_pending ?? 0)
                      + (vol?.party_actions.join_requests_pending ?? 0)}{' '}
                    cooking-party join request(s) awaiting hosts.
                  </Text>
                ) : null}
                {sup && !coord && sup.pending.pending_actions ? (
                  <Text style={typography.body}>
                    {sup.pending.recognition_drafts} recognition draft(s) ·{' '}
                    {sup.pending.applications_pending} application(s) ·{' '}
                    {sup.pending.duplicate_reviews_open} duplicate review(s).
                  </Text>
                ) : null}
              </Card>
            ) : null}
            {vol ? <VolunteerSection vol={vol} reload={summary.reload} /> : null}
            {coord ? (
              <>
                <SectionTitle>
                  {coord.shelters.length > 1
                    ? 'Your shelters — queues' : 'Your shelter — queue'}
                </SectionTitle>
                {coord.shelters.length === 0
                  ? <EmptyState title="No shelter assigned"
                      message="A supervisor assigns you a shelter to coordinate; its queue will appear here." />
                  : coord.shelters.map((row) => (
                      <CoordinatorShelterCard key={row.shelter.id} row={row} />))}
              </>
            ) : null}
            {sup ? <SupervisorSection sup={sup} /> : null}
            {!vol && !coord && !sup ? (
              <EmptyState title="Welcome"
                message={hasFamily
                  ? 'Join a shelter in this program to start receiving shift offers.'
                  : 'Register your family to volunteer, or ask a supervisor about coordinator access.'} />
            ) : null}
            <Button title="Recognition and awards" variant="secondary"
              onPress={() => navigation.navigate('Recognition')} />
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
