import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type {
  AutoSchedulingInfo, Offer, OfferedSunday, SchedulingMode, ServiceRecord,
  WhatsAppBatchStatus, WhatsAppOptIn, WhatsAppOptInStatus,
  WhatsAppSendBatch,
} from '../api/types';
import { formatDate, localTodayISO, parseApiDate } from '../utils/format';
import { colors, radius, spacing, typography } from '../theme';
import { api } from '../api/client';
import {
  Button, Card, Chip, confirmAction, Notice,
} from './ui';

/** Shared WhatsApp-guardrail labels/display (docs/roles.md). Copy is
 * plain about the two opt-out levels so organizers never confuse
 * MANUAL (manual-only) with LEAVE/STOP (program opt-out). */

export const OPT_IN_LABEL: Record<WhatsAppOptInStatus, string> = {
  unknown: 'not recorded yet',
  attested: 'agreed (organizer recorded)',
  confirmed: 'agreed',
  opted_out: 'opted out',
};
export const OPT_IN_HELP: Record<WhatsAppOptInStatus, string> = {
  unknown: 'Not recorded yet, so no Sunday messages are sent until it is.',
  attested: 'Agreed, as recorded by an organizer. WhatsApp is how they sign in.',
  confirmed: 'Agreed. WhatsApp is how they sign in.',
  opted_out: 'Opted out (LEAVE/STOP): no program messages. An organizer cannot override a STOP; only the volunteer can agree again.',
};
export const SCHEDULING_LABEL: Record<SchedulingMode, string> = {
  auto: 'Auto-scheduling on',
  manual_only: 'Auto-scheduling off',
};
export const BATCH_STATUS_LABEL: Record<WhatsAppBatchStatus, string> = {
  awaiting_review: 'Trial sent — awaiting your review',
  warning: 'Warning — high opt-out rate',
  paused: 'Paused',
  completed: 'Completed — all queued welcomes sent',
};

export function schedulingModeOf(optIn?: WhatsAppOptIn | null): SchedulingMode {
  // Off by default: auto only when the API says an organizer
  // enabled it. Absent data is off, never a guessed "auto".
  if (optIn?.scheduling_mode) return optIn.scheduling_mode;
  return optIn?.auto_scheduling_enabled
    && !optIn?.auto_scheduling_opted_out ? 'auto' : 'manual_only';
}

/** WhatsApp agreement is implied by sign-in (the code arrives on
 * WhatsApp), so it is a small plain line, never a highlighted
 * chip. Only the exceptions need organizer attention: not
 * recorded yet (no Sunday messages) and opted out (protected).
 * Auto-scheduling keeps its own clear On/Off card; here it is
 * plain text too. */
export function OptInLine({ status, mode }: {
  status?: WhatsAppOptInStatus; mode?: SchedulingMode;
}) {
  if (!status && !mode) return null;
  const parts: string[] = [];
  if (status) parts.push(`WhatsApp: ${OPT_IN_LABEL[status]}`);
  if (status === 'unknown') parts.push('no Sunday messages yet');
  if (status !== 'opted_out' && mode) {
    parts.push(SCHEDULING_LABEL[mode].toLowerCase());
  }
  return <Text style={typography.small}>{parts.join(' · ')}</Text>;
}

/* --- Auto-scheduling: family/organizer mode, organizer main --- */

/** Explicit mode only: absent data means "not shown", never a
 * guessed "auto". (schedulingModeOf above keeps the organizer
 * list's older default; volunteer-facing copy uses this.) */
export function explicitSchedulingMode(
  info?: AutoSchedulingInfo | WhatsAppOptIn | null,
): SchedulingMode | undefined {
  if (!info) return undefined;
  if (info.scheduling_mode) return info.scheduling_mode;
  if (info.auto_scheduling_enabled !== undefined) {
    return info.auto_scheduling_enabled
      && !info.auto_scheduling_opted_out ? 'auto' : 'manual_only';
  }
  if (info.auto_scheduling_opted_out) return 'manual_only';
  return undefined;
}

export function mainShelterOf(
  ...sources: (AutoSchedulingInfo | WhatsAppOptIn | {
    main_shelter_id?: unknown; main_shelter_name?: string | null;
    main_shelter?: { id: unknown; name: string } | null;
  } | null | undefined)[]
): { id?: string; name?: string } {
  for (const src of sources) {
    if (!src) continue;
    const nested = 'main_shelter' in src ? src.main_shelter : undefined;
    const id = ('main_shelter_id' in src ? src.main_shelter_id : undefined)
      ?? nested?.id;
    const name = ('main_shelter_name' in src
      ? src.main_shelter_name : undefined) ?? nested?.name;
    if (id !== undefined && id !== null || name) {
      return {
        id: id === undefined || id === null ? undefined : String(id),
        name: name ?? undefined,
      };
    }
  }
  return {};
}

export function offeredSundayOf(
  ...sources: (AutoSchedulingInfo | WhatsAppOptIn | {
    offered_sunday?: OfferedSunday | null;
    next_offered_sunday?: OfferedSunday | null;
  } | null | undefined)[]
): OfferedSunday | undefined {
  for (const src of sources) {
    const offered = src?.offered_sunday ?? src?.next_offered_sunday;
    if (offered?.date || offered?.shelter_name) return offered;
  }
  return undefined;
}

export function offeredSundayText(offered?: OfferedSunday | null): string {
  if (!offered) return '';
  return [offered.date ? formatDate(offered.date) : '',
    offered.shelter_name ?? ''].filter(Boolean).join(' at ');
}

/** Date-only ISO shifted by whole days, in local calendar terms. */
export function addDaysISO(dateISO: string, days: number): string {
  const d = parseApiDate(dateISO.slice(0, 10));
  d.setDate(d.getDate() + days);
  return localTodayISO(d);
}

/** Latest successful cooking party on or before today: a served
 * record that involved cooking (delivery-only does not count), or
 * a past accepted/completed Sunday the family cooked for. */
export function lastSuccessfulCookingPartyDate(input: {
  serviceRecords?: ServiceRecord[];
  pastOffers?: Offer[];
  fallback?: string | null;
}): string | undefined {
  const today = localTodayISO();
  const dates: string[] = [];
  for (const r of input.serviceRecords ?? []) {
    const kind = (r.kind ?? '').toLowerCase();
    const cooked = !kind || kind.includes('cook') || kind === 'service'
      || kind === 'party';
    if (cooked && r.verified !== false && r.service_date) {
      dates.push(r.service_date.slice(0, 10));
    }
  }
  for (const o of input.pastOffers ?? []) {
    const status = (o.status ?? '').toLowerCase();
    const role = (o.role ?? '').toLowerCase();
    if (['accepted', 'confirmed', 'completed'].includes(status)
      && role.includes('cook') && o.shift?.date) {
      dates.push(o.shift.date.slice(0, 10));
    }
  }
  if (input.fallback) dates.push(input.fallback.slice(0, 10));
  return dates.filter((d) => d <= today).sort().pop();
}

/** No auto-scheduling offer before one week after the last
 * successful cooking party. The API's date wins when it sends one;
 * otherwise it is that party date + 7 days. */
export function autoSchedulingEligibleFrom(input: {
  info?: AutoSchedulingInfo | WhatsAppOptIn | null;
  lastCookingPartyDate?: string | null;
}): string | undefined {
  const fromApi = input.info?.auto_scheduling_eligible_from
    ?? input.info?.eligible_from
    ?? (input.info && 'eligibility_date' in input.info
      ? input.info.eligibility_date : undefined);
  if (fromApi) return fromApi.slice(0, 10);
  const last = input.lastCookingPartyDate
    ?? input.info?.last_successful_cooking_party_date
    ?? (input.info && 'last_cooking_party_date' in input.info
      ? input.info.last_cooking_party_date : undefined);
  return last ? addDaysISO(last, 7) : undefined;
}

/** Plain eligibility line shared by the volunteer and organizer
 * views, so both say the same date and the same rule. */
export function eligibilityText(input: {
  eligibleFrom?: string;
  lastCookingPartyDate?: string | null;
  /** "your family" for volunteers, the family name for organizers. */
  subject?: string;
}): string {
  const subject = input.subject ?? 'your family';
  const last = input.lastCookingPartyDate
    ? ` Last successful cooking party: ${formatDate(input.lastCookingPartyDate)}.`
    : '';
  if (!input.eligibleFrom) {
    return `No successful cooking party yet, so there is no `
      + `one-week wait before an offer for ${subject}.`;
  }
  if (input.eligibleFrom > localTodayISO()) {
    return `Eligible for an auto-scheduling offer from `
      + `${formatDate(input.eligibleFrom)} — one week after the last `
      + `successful cooking party. No offer before that date.${last}`;
  }
  return `Eligible for auto-scheduling offers since `
    + `${formatDate(input.eligibleFrom)} — one week after the last `
    + `successful cooking party.${last}`;
}

/** Family auto-scheduling card: clear On/Off status and main
 * shelter, with an explicit Turn on / Turn off button. Turning
 * on needs an organizer-set main shelter; without one the
 * button asks an organizer to set it (request recorded, stays
 * off). Joining/leaving shelters stays the family's own choice
 * (My shelters) and never sets the main shelter. */
export function AutoSchedulingStatusCard({ info, mainShelterName,
  joinedShelterNames, offeredSunday, lastCookingPartyDate,
  onJoinShelter, programSlug, onChanged }: {
  info?: AutoSchedulingInfo | WhatsAppOptIn | null;
  mainShelterName?: string;
  joinedShelterNames: string[];
  offeredSunday?: OfferedSunday;
  lastCookingPartyDate?: string | null;
  onJoinShelter?: () => void;
  programSlug?: string;
  onChanged?: () => void | Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  // Local override so the card reflects the toggle immediately,
  // before the parent reload lands.
  const [localInfo, setLocalInfo] = useState<
    AutoSchedulingInfo | undefined>();
  const shown = localInfo ?? info;
  const mode = explicitSchedulingMode(shown) ?? 'manual_only';
  const on = mode === 'auto';
  const requested = Boolean(shown?.auto_scheduling_requested) && !on;
  const offered = offeredSunday ?? offeredSundayOf(shown);
  const eligibleFrom = autoSchedulingEligibleFrom(
    { info: shown, lastCookingPartyDate });

  const toggle = async (turnOn: boolean) => {
    if (!programSlug) return;
    const ok = await confirmAction(
      turnOn
        ? (mainShelterName
          ? 'Turn on auto-scheduling?'
          : 'Ask an organizer to set your main shelter?')
        : (requested
          ? 'Cancel your request?' : 'Turn off auto-scheduling?'),
      turnOn
        ? (mainShelterName
          ? `Main shelter: ${mainShelterName}\n\n`
            + 'Sundays at your main shelter may be offered to '
            + 'your family automatically on WhatsApp, starting '
            + 'with the next open Sunday. Nearby shelters that '
            + 'still need a family that Sunday are grouped into '
            + 'the same cooking party when you accept. No offer '
            + 'before one week after your last successful '
            + 'cooking party. Nothing is booked without your '
            + 'reply, and you can turn this off any time.'
          : 'An organizer sets your main shelter for automatic '
            + 'Sunday offers. We will record your request for '
            + 'an organizer. Auto-scheduling stays off until '
            + 'they set it. You can still pick Sundays '
            + 'yourselves any time.')
        : (requested
          ? 'Your request to an organizer will be cancelled. '
            + 'Auto-scheduling stays off.'
          : 'No Sundays will be offered automatically. Your '
            + 'family can still pick Sundays itself and will '
            + 'still get confirmations and reminders for Sundays '
            + 'you chose. You can turn auto-scheduling back on '
            + 'any time.'),
      turnOn
        ? (mainShelterName ? 'Turn on' : 'Ask organizer')
        : (requested ? 'Cancel request' : 'Turn off'));
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.setMyAutoScheduling(
        programSlug, turnOn);
      if (result.auto_scheduling) setLocalInfo(result.auto_scheduling);
      const resultOffered = result.offered_sunday
        ?? offeredSundayOf(result.auto_scheduling);
      setNotice(result.request_pending
        ? 'Request sent to an organizer to set your main '
          + 'shelter. Auto-scheduling stays off until then.'
        : turnOn
          ? `Auto-scheduling is on`
            + `${result.main_shelter_name ?? mainShelterName
              ? ` for ${result.main_shelter_name
                ?? mainShelterName}` : ''}.`
            + (resultOffered
              ? ` Offered Sunday: ${offeredSundayText(resultOffered)}.`
              : ' No Sunday offered yet.')
          : requested
            ? 'Request cancelled. Auto-scheduling is off.'
            : 'Auto-scheduling is off. Your family can still '
              + 'pick Sundays itself.');
      await onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Auto-scheduling was not changed. Nothing was changed.');
    } finally { setBusy(false); }
  };

  return (
    <Card>
      <Text style={typography.heading}>Auto-scheduling</Text>
      <View style={styles.chipRow}>
        <Chip label={on ? 'On' : 'Off'} selected={on} />
        {requested
          ? <Chip label="Asked an organizer for a main shelter" />
          : null}
      </View>
      <Text style={typography.body}>
        Main shelter: {mainShelterName ?? 'not set yet'}
        {mainShelterName ? ' (set by an organizer)' : ''}
      </Text>
      <Text style={typography.body}>
        {on
          ? (mainShelterName
            ? 'Sundays at your main shelter may be offered to '
              + 'your family automatically on WhatsApp. Reply to '
              + 'accept or pass — nothing is booked without '
              + 'your reply.'
            : 'On, but no main shelter is set yet, so no '
              + 'Sundays can be offered automatically. An '
              + 'organizer sets the main shelter.')
          : requested
            ? 'Off for now. An organizer has your request to '
              + 'set a main shelter. Once they set it, you can '
              + 'turn auto-scheduling on here. You can still '
              + 'pick Sundays yourselves any time.'
            : mainShelterName
              ? 'Off: no Sundays are offered automatically. '
                + 'Your family picks Sundays itself, and still '
                + 'gets confirmations and reminders for Sundays '
                + 'you chose. Turn it on any time.'
              : 'Off: no Sundays are offered automatically. '
                + 'Your family picks Sundays itself. To turn '
                + 'auto-scheduling on, an organizer first sets '
                + 'your main shelter — ask them below.'}
      </Text>
      {joinedShelterNames.length ? (
        <Text style={typography.small}>
          Joined: {joinedShelterNames.join(', ')}
        </Text>
      ) : (
        <Text style={typography.small}>
          Your family has not joined a shelter yet. Joining is
          your choice and does not set your main shelter.
        </Text>
      )}
      {offered && on ? (
        <Text style={typography.body}>
          Offered Sunday: {offeredSundayText(offered)} — waiting
          for your family&apos;s reply.
        </Text>
      ) : null}
      {on ? (
        <Text style={typography.small}>
          {eligibilityText({ eligibleFrom, lastCookingPartyDate })}
        </Text>
      ) : null}
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {programSlug ? (
        on ? (
          <Button title="Turn off auto-scheduling"
            variant="secondary" loading={busy}
            onPress={() => void toggle(false)} />
        ) : requested ? (
          <Button title="Cancel request" variant="secondary"
            loading={busy} onPress={() => void toggle(false)} />
        ) : mainShelterName ? (
          <Button title="Turn on auto-scheduling" loading={busy}
            onPress={() => void toggle(true)} />
        ) : (
          <Button title="Ask organizer to set main shelter"
            loading={busy} onPress={() => void toggle(true)} />
        )
      ) : null}
      {onJoinShelter && joinedShelterNames.length === 0 ? (
        <Button title="Join a shelter" variant="secondary"
          onPress={onJoinShelter} />
      ) : null}
    </Card>
  );
}

export function welcomeBatchText(optIn?: WhatsAppOptIn | null): string | undefined {
  const batch = optIn?.welcome_batch;
  if (!batch) return undefined;
  const parts = [
    `Welcome batch: ${BATCH_STATUS_LABEL[batch.batch_status] ?? batch.batch_status}`,
    `welcome ${batch.welcome_status}`,
  ];
  if (batch.outcome) parts.push(`reply: ${batch.outcome.replace(/_/g, ' ')}`);
  if (batch.cleanup_marked) parts.push('marked for cleanup');
  return parts.join(' · ');
}

const REASON_CODE_LABEL: Record<string, string> = {
  block_report: 'Block/report signal',
  blocks_reports: 'Block/report signal',
  program_opt_out: 'Program opt-outs/STOPs',
  opt_out: 'Program opt-outs/STOPs',
  opt_outs: 'Program opt-outs/STOPs',
  stop: 'STOPs',
  invalid: 'Invalid numbers',
  invalid_numbers: 'Invalid numbers',
  opt_out_rate: 'Program opt-out/STOP rate',
  opt_out_percent: 'Program opt-out/STOP rate',
};

/** Per-chunk warning reasons exactly as the API reports them (never
 * derived from cumulative metrics — a chunk is judged on its own,
 * and a bad chunk's warning stays until re-acknowledged). */
export function warningReasons(batch: WhatsAppSendBatch): string[] {
  const format = (r: NonNullable<WhatsAppSendBatch['warning_reasons']>[number]) => {
    if (r.message) return r.message;
    if (r.detail) return r.detail;
    const label = (r.code && REASON_CODE_LABEL[r.code])
      ?? (r.code ? r.code.replace(/_/g, ' ') : 'Warning trigger');
    const chunk = r.chunk_number ? `Chunk ${r.chunk_number}: ` : '';
    const count = r.count !== undefined
      ? ` — ${r.count}${r.threshold !== undefined ? ` (threshold ${r.threshold})` : ''}`
      : '';
    return `${chunk}${label}${count}`;
  };
  const batchReasons = (batch.warning_reasons ?? []).map(format);
  if (batchReasons.length) return batchReasons;
  return (batch.chunks ?? []).flatMap(
    (chunk) => (chunk.warning_reasons ?? []).map(format));
}

export interface BatchGate {
  /** True only when the API reports the observation lock. */
  locked: boolean;
  unlocksAt?: Date;
  windowHours?: number;
  chunkSentAt?: Date;
  reasons: string[];
  chunkMetrics?: Partial<WhatsAppSendBatch['metrics']>;
}

/** Trial-batch gate state (docs/api.md): observation window lock +
 * per-chunk warnings, snapshotted at batch creation. */
export function batchGate(batch: WhatsAppSendBatch, now = new Date()): BatchGate {
  const observation = batch.observation;
  const unlockRaw = observation?.unlock_at ?? batch.observation_unlock_at
    ?? undefined;
  const unlocksAt = unlockRaw ? new Date(unlockRaw) : undefined;
  const validUnlock = unlocksAt && !Number.isNaN(unlocksAt.getTime())
    ? unlocksAt : undefined;
  const reportedLocked = observation?.locked ?? batch.observation_locked
    ?? batch.continue_locked;
  const locked = observation?.enabled === false
    ? false
    : reportedLocked !== undefined
      ? Boolean(reportedLocked) && (!validUnlock || validUnlock > now)
      : Boolean(validUnlock && validUnlock > now);
  const chunkSentAt = batch.last_chunk_sent_at
    ? new Date(batch.last_chunk_sent_at) : undefined;
  const chunks = batch.chunks ?? [];
  return {
    locked,
    unlocksAt: validUnlock,
    windowHours: observation?.window_hours ?? batch.observation_window_hours,
    chunkSentAt: chunkSentAt && !Number.isNaN(chunkSentAt.getTime())
      ? chunkSentAt : undefined,
    reasons: warningReasons(batch),
    chunkMetrics: chunks.length
      ? chunks[chunks.length - 1].metrics : undefined,
  };
}

export function formatCountdown(ms: number): string {
  if (ms <= 0) return 'now';
  const minutes = Math.ceil(ms / 60000);
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'}`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours}h ${rest}m` : `${hours} hour${hours === 1 ? '' : 's'}`;
}

/** Observation-window countdown. Calls onUnlock once the unlock time
 * passes so the screen can refresh the batch from the API (the
 * server, not this clock, decides whether Continue is allowed). */
export function ObservationNotice({ batch, onUnlock }: {
  batch: WhatsAppSendBatch; onUnlock?: () => void;
}) {
  const [now, setNow] = useState(() => new Date());
  const gate = batchGate(batch, now);
  const unlockMs = gate.unlocksAt?.getTime();
  useEffect(() => {
    if (!gate.locked) return undefined;
    const timer = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(timer);
  }, [gate.locked]);
  const wasLocked = useRef(false);
  useEffect(() => {
    if (gate.locked) wasLocked.current = true;
    else if (wasLocked.current && unlockMs && unlockMs <= now.getTime()) {
      wasLocked.current = false;
      onUnlock?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gate.locked, unlockMs, now]);
  if (!gate.locked && !gate.unlocksAt) return null;
  if (!gate.locked) {
    return (
      <Text style={typography.small}>
        Observation window ended
        {gate.unlocksAt ? ` ${gate.unlocksAt.toLocaleString()}` : ''}.
        Continue is unlocked — review the replies/opt-outs first.
      </Text>
    );
  }
  return (
    <View style={styles.lockBox} accessibilityRole="alert">
      <Text style={styles.lockTitle}>Observation window — Continue is locked</Text>
      <Text style={styles.warningBody}>
        {gate.windowHours
          ? `Wait ${gate.windowHours} hour${gate.windowHours === 1 ? '' : 's'} after a trial chunk before sending the next one, so replies, opt-outs and blocks have time to arrive. `
          : 'Wait for the observation window after a trial chunk before sending the next one, so replies, opt-outs and blocks have time to arrive. '}
        {gate.chunkSentAt
          ? `This chunk was sent ${gate.chunkSentAt.toLocaleString()}. ` : ''}
        {gate.unlocksAt
          ? `Continue unlocks ${gate.unlocksAt.toLocaleString()} (in ${formatCountdown(gate.unlocksAt.getTime() - now.getTime())}).`
          : 'The unlock time was not reported by the server.'}
      </Text>
      <Text style={styles.warningBody}>
        Sending early needs an explicit override with a reason, and is
        recorded.
      </Text>
    </View>
  );
}

/** Prominent high-opt-out warning: clean the list, or the WhatsApp
 * account might get blocked. Shown wherever a batch is displayed. */
export function BatchWarning({ batch }: { batch: WhatsAppSendBatch }) {
  const reasons = warningReasons(batch);
  if (!batch.warning_active && reasons.length === 0) return null;
  return (
    <View style={styles.warningBox} accessibilityRole="alert">
      <Text style={styles.warningTitle}>
        Warning: too many opt-outs in the welcome message group
      </Text>
      {batch.warning_message ? (
        <Text style={styles.warningBody}>{batch.warning_message}</Text>
      ) : null}
      {reasons.length ? (
        <>
          <Text style={styles.warningBody}>
            Why this chunk triggered a warning:
          </Text>
          {reasons.map((reason, i) => (
            <Text key={`${i}-${reason}`} style={styles.warningBody}>
              • {reason}
            </Text>
          ))}
        </>
      ) : null}
      <Text style={styles.warningBody}>
        Clean the list before sending more, or the WhatsApp account
        might get blocked. Continuing past this warning needs your
        explicit confirmation and is recorded.
      </Text>
    </View>
  );
}

const METRIC_ROWS: [keyof WhatsAppSendBatch['metrics'], string][] = [
  ['sent', 'Sent'], ['delivered', 'Delivered'], ['read', 'Read'],
  ['replies', 'Replies'], ['stay', 'Stay (YES)'],
  ['manual_only', 'Manual-only (MANUAL)'],
  ['program_opt_outs', 'Program opt-outs (LEAVE)'],
  ['stops', 'STOPs'], ['blocks_reports', 'Blocks/reports'],
  ['invalid_numbers', 'Invalid numbers'],
  ['queued', 'Still queued'], ['total', 'Total in batch'],
];

/** Trial-batch metrics grid (sent/delivered/read/replies/stay/
 * manual/program opt-out/STOP/blocks/invalid + queued/total). */
export function BatchMetrics({ batch }: { batch: WhatsAppSendBatch }) {
  const m = batch.metrics;
  return (
    <View>
      <Text style={typography.small}>
        Batch size {batch.batch_size} · warning above{' '}
        {batch.opt_out_threshold_percent}% program opt-out/STOP of sent
        {m.negative_rate_percent !== undefined
          ? ` · currently ${Math.round(m.negative_rate_percent)}%` : ''}
      </Text>
      <View style={styles.metricGrid}>
        {METRIC_ROWS.map(([key, label]) => (
          <View key={key} style={styles.metricCell}>
            <Text style={styles.metricValue}>{m[key] ?? 0}</Text>
            <Text style={styles.metricLabel}>{label}</Text>
          </View>
        ))}
      </View>
    </View>
  );
}

/** Compact batch status block reused after upload and on the review
 * screen: status, warning, metrics, who continued/acknowledged. */
export function BatchSummary({ batch, onRefreshUnlock }: {
  batch: WhatsAppSendBatch; onRefreshUnlock?: () => void;
}) {
  const gate = batchGate(batch);
  const chunk = gate.chunkMetrics;
  return (
    <View style={{ gap: spacing.sm }}>
      <Text style={typography.body}>
        {BATCH_STATUS_LABEL[batch.status] ?? batch.status}
      </Text>
      <BatchWarning batch={batch} />
      <ObservationNotice batch={batch} onUnlock={onRefreshUnlock} />
      {(batch.chunks ?? []).length ? (
        <View style={{ gap: 4 }}>
          <Text style={typography.body}>Per chunk</Text>
          {(batch.chunks ?? []).map((c, i) => {
            const m = c.metrics ?? {};
            return (
              <Text key={c.chunk_number ?? i} style={typography.small}>
                Chunk {c.chunk_number ?? i + 1}: {m.sent ?? 0} sent ·{' '}
                {m.delivered ?? 0} delivered · {m.read ?? 0} read ·{' '}
                {m.replies ?? 0} replies · {m.stay ?? 0} stay ·{' '}
                {m.manual_only ?? 0} manual-only ·{' '}
                {m.program_opt_outs ?? 0} program opt-outs ·{' '}
                {m.stops ?? 0} STOPs · {m.blocks_reports ?? 0}{' '}
                blocks/reports · {m.invalid_numbers ?? 0} invalid
                {c.warning_active ? ' · WARNING' : ''}
              </Text>
            );
          })}
          <Text style={typography.small}>
            Each chunk is judged on its own — cumulative totals never
            clear a bad chunk, and its warning must be re-acknowledged
            on every later Continue.
          </Text>
        </View>
      ) : chunk ? (
        <Text style={typography.small}>
          Latest chunk: {chunk.sent ?? 0} sent · {chunk.delivered ?? 0}{' '}
          delivered · {chunk.read ?? 0} read · {chunk.replies ?? 0} replies
          {' '}· {chunk.stay ?? 0} stay · {chunk.manual_only ?? 0} manual-only
          {' '}· {chunk.program_opt_outs ?? 0} program opt-outs ·{' '}
          {chunk.stops ?? 0} STOPs · {chunk.blocks_reports ?? 0}{' '}
          blocks/reports · {chunk.invalid_numbers ?? 0} invalid
        </Text>
      ) : null}
      {batch.block_report_threshold_count !== undefined
        || batch.opt_out_threshold_count !== undefined
        || batch.invalid_threshold_count !== undefined ? (
        <Text style={typography.small}>
          Warning triggers for this batch (per chunk):{' '}
          {batch.block_report_threshold_count
            ? `${batch.block_report_threshold_count}+ block/report` : 'block/report trigger off'}
          {' · '}
          {batch.opt_out_threshold_count
            ? `${batch.opt_out_threshold_count}+ program opt-out/STOP` : 'opt-out count trigger off'}
          {' · '}
          {batch.invalid_threshold_count
            ? `${batch.invalid_threshold_count}+ invalid` : 'invalid trigger off'}
          {batch.opt_out_threshold_percent
            ? ` · opt-out/STOP rate above ${batch.opt_out_threshold_percent}%` : ''}
          {gate.windowHours !== undefined
            ? gate.windowHours > 0
              ? ` · observation window ${gate.windowHours}h`
              : ' · observation window disabled'
            : ''}
        </Text>
      ) : null}
      <BatchMetrics batch={batch} />
      {batch.observation?.override_by_phone
        || batch.observation?.override_reason ? (
        <Text style={typography.small}>
          Observation override
          {batch.observation.override_by_phone
            ? ` by ${batch.observation.override_by_phone}` : ''}
          {batch.observation.override_at
            ? ` · ${new Date(batch.observation.override_at).toLocaleString()}` : ''}
          {batch.observation.override_reason
            ? ` — ${batch.observation.override_reason}` : ''}
        </Text>
      ) : null}
      {batch.warning_acknowledged_by_phone ? (
        <Text style={typography.small}>
          Warning acknowledged by {batch.warning_acknowledged_by_phone}
          {batch.warning_acknowledged_at
            ? ` · ${new Date(batch.warning_acknowledged_at).toLocaleString()}`
            : ''}
        </Text>
      ) : null}
      {batch.last_continued_by_phone ? (
        <Text style={typography.small}>
          Last continued by {batch.last_continued_by_phone}
          {batch.last_continued_at
            ? ` · ${new Date(batch.last_continued_at).toLocaleString()}`
            : ''}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  warningBox: {
    backgroundColor: '#FDECEA', borderWidth: 2, borderColor: colors.danger,
    borderRadius: radius.md, padding: spacing.md, gap: spacing.xs,
  },
  warningTitle: { fontSize: 17, fontWeight: '700', color: colors.danger },
  warningBody: { fontSize: 15, color: colors.text },
  lockBox: {
    backgroundColor: '#FFF4D6', borderWidth: 2, borderColor: colors.warning,
    borderRadius: radius.md, padding: spacing.md, gap: spacing.xs,
  },
  lockTitle: { fontSize: 17, fontWeight: '700', color: colors.warning },
  metricGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  metricCell: {
    width: '31%', backgroundColor: colors.cream, borderWidth: 1,
    borderColor: colors.border, borderRadius: radius.md,
    padding: spacing.sm, alignItems: 'center',
  },
  metricValue: { fontSize: 20, fontWeight: '700', color: colors.purple },
  metricLabel: { fontSize: 12, color: colors.muted, textAlign: 'center' },
});
