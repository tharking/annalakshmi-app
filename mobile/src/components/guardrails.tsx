import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import type {
  AutoSchedulingInfo, Id, Offer, OfferedSignup, SchedulingMode,
  ServiceRecord, Shelter,
  WhatsAppBatchStatus, WhatsAppOptIn,
  WhatsAppSendBatch,
} from '../api/types';
import { formatDate, localTodayISO, parseApiDate } from '../utils/format';
import { colors, radius, spacing, typography } from '../theme';
import { api } from '../api/client';
import {
  Button, Card, Chip, confirmAction, Notice,
} from './ui';
import { NearbyShelterPicker } from './NearbyShelterPicker';
import { storage } from '../utils/storage';
import {
  mappedNamesFromResponse, nearbyMappingNote, nearbyShelters,
} from '../utils/nearbyShelters';

/** Shared WhatsApp-guardrail labels/display (docs/roles.md). Copy is
 * plain about the two opt-out levels so organizers never confuse
 * MANUAL (manual-only) with LEAVE/STOP (program opt-out). */

export const SCHEDULING_LABEL: Record<SchedulingMode, string> = {
  auto: 'Volunteer invitations on',
  manual_only: 'Volunteer invitations off',
};
export const BATCH_STATUS_LABEL: Record<WhatsAppBatchStatus, string> = {
  awaiting_review: 'Trial sent — awaiting your review',
  warning: 'Warning — high opt-out rate',
  paused: 'Paused',
  completed: 'Completed — all queued welcomes sent',
};

/** "Invite me to serve" (Kamal, Dec 31 2026): the family-facing
 * name for automatic volunteer invitations. Invitation only,
 * small batches, reminder before the next family. Internal API
 * names stay auto_scheduling. */
export const INVITE_SERVE_TITLE = 'Invite me to serve';
export const INVITE_SERVE_COPY =
  'When a Signup at my shelters needs a host or delivery, '
  + 'invite my family automatically. Invitation only. Nothing '
  + 'is assigned until we accept. To avoid spam, we invite '
  + 'only a few families at a time and remind you before '
  + 'inviting the next family. You can decline or ask for '
  + 'another date.';
export const INVITE_SERVE_DISMISS_DAYS = 90;

export function schedulingModeOf(optIn?: WhatsAppOptIn | null): SchedulingMode {
  // Off by default: auto only when the API says an organizer
  // enabled it. Absent data is off, never a guessed "auto".
  if (optIn?.scheduling_mode) return optIn.scheduling_mode;
  return optIn?.auto_scheduling_enabled
    && !optIn?.auto_scheduling_opted_out ? 'auto' : 'manual_only';
}

/** Organizer list rows show volunteer invitations only. WhatsApp
 * consent is not organizer UX (Kamal, Dec 23 2026): sign-in and
 * welcome-no-opt-out mean opted in, and the family toggles
 * WhatsApp messages in its own profile. */
export function SchedulingLine({ mode }: { mode?: SchedulingMode }) {
  if (!mode) return null;
  return (
    <Text style={typography.small}>
      {SCHEDULING_LABEL[mode]}
    </Text>
  );
}

/* --- Auto-scheduling: family/organizer mode, nearby shelters --- */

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

/** Mapped shelter names from whichever payload carries them:
 * mapped_shelter_names, or the active shelter_mappings rows.
 */
export function mappedShelterNamesOf(
  ...sources: ({ mapped_shelter_names?: string[] | null;
    shelter_mappings?: { shelter_name: string;
      is_active?: boolean }[] | null;
  } | null | undefined)[]
): string[] {
  const names: string[] = [];
  for (const src of sources) {
    if (!src) continue;
    for (const name of src.mapped_shelter_names ?? []) {
      if (name && !names.includes(name)) names.push(name);
    }
    for (const mapping of src.shelter_mappings ?? []) {
      if (mapping.is_active !== false && mapping.shelter_name
        && !names.includes(mapping.shelter_name)) {
        names.push(mapping.shelter_name);
      }
    }
  }
  return names;
}

export function offeredSignupOf(
  ...sources: (AutoSchedulingInfo | WhatsAppOptIn | {
    offered_sunday?: OfferedSignup | null;
    next_offered_sunday?: OfferedSignup | null;
  } | null | undefined)[]
): OfferedSignup | undefined {
  for (const src of sources) {
    const offered = src?.offered_sunday ?? src?.next_offered_sunday;
    if (offered?.date || offered?.shelter_name) return offered;
  }
  return undefined;
}

export function offeredSignupText(offered?: OfferedSignup | null): string {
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

/** Latest successful hosted Signup on or before today: a served
 * record that involved cooking (delivery-only does not count), or
 * a past accepted/completed Signup the family cooked for. */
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

/** Phase 2 deleted the one-week gap: no eligibility wait.
 * Kept returning undefined so callers show no wait line. */
export function autoSchedulingEligibleFrom(input: {
  info?: AutoSchedulingInfo | WhatsAppOptIn | null;
  lastCookingPartyDate?: string | null;
}): string | undefined {
  void input;
  return undefined;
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
    ? ` Last successful hosted Signup: ${formatDate(input.lastCookingPartyDate)}.`
    : '';
  void input.eligibleFrom;
  return `Eligible for volunteer invitations: families who have `
    + `not served in the longest time are invited first.${last}`;
}

/** Family auto-scheduling card: clear On/Off status and the
 * shelters the family is mapped to, explicit Turn on / Turn off.
 * No organizer approval (Kamal, Dec 25 2026): turning on needs at
 * least one mapped shelter, picked here as a nearby shelter (its
 * direct 10-mile neighbors are mapped too). Blocked families are
 * refused by the API and get no offers. */
export function AutoSchedulingStatusCard({ info,
  mappedShelterNames, joinedShelterNames, offeredSignup,
  lastCookingPartyDate, onJoinShelter, programSlug, onChanged,
  collapsed, promptDismissalKey }: {
  info?: AutoSchedulingInfo | WhatsAppOptIn | null;
  mappedShelterNames?: string[];
  joinedShelterNames: string[];
  offeredSignup?: OfferedSignup;
  lastCookingPartyDate?: string | null;
  onJoinShelter?: () => void;
  programSlug?: string;
  onChanged?: () => void | Promise<void>;
  /** Home/Signups prompt: summary with expand, so serving
   * comes first. */
  collapsed?: boolean;
  /** When set, "Not now" hides the collapsed prompt for
   * INVITE_SERVE_DISMISS_DAYS. Permanent toggle stays in
   * Profile/Family details. */
  promptDismissalKey?: string;
}) {
  const [expanded, setExpanded] = useState(!collapsed);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  // Local override so the card reflects the toggle immediately,
  // before the parent reload lands.
  const [localInfo, setLocalInfo] = useState<
    AutoSchedulingInfo | undefined>();
  const [localMapped, setLocalMapped] = useState<string[]>([]);
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    if (!collapsed || !promptDismissalKey) return;
    let live = true;
    void storage.getItemAsync(promptDismissalKey).then((v) => {
      if (live && v && v > localTodayISO()) setDismissed(true);
    });
    return () => { live = false; };
  }, [collapsed, promptDismissalKey]);
  const dismissPrompt = () => {
    setDismissed(true);
    if (promptDismissalKey) {
      void storage.setItemAsync(promptDismissalKey,
        addDaysISO(localTodayISO(), INVITE_SERVE_DISMISS_DAYS));
    }
  };
  const [shelters, setShelters] = useState<Shelter[]>([]);
  const [pickedId, setPickedId] = useState<Id | undefined>();
  const shown = localInfo ?? info;
  const mode = explicitSchedulingMode(shown) ?? 'manual_only';
  const on = mode === 'auto';
  const mappedNames = [...new Set([
    ...(mappedShelterNames ?? []), ...joinedShelterNames,
    ...mappedShelterNamesOf(shown), ...localMapped,
  ])];
  const hasMapped = mappedNames.length > 0;
  const picked = shelters.find(
    (s) => String(s.id) === String(pickedId));
  useEffect(() => {
    if (!expanded || !programSlug) return;
    let live = true;
    api.shelters(programSlug)
      .then((rows) => { if (live) setShelters(rows); })
      .catch(() => undefined);
    return () => { live = false; };
  }, [expanded, programSlug]);
  const offered = offeredSignup ?? offeredSignupOf(shown);
  const eligibleFrom = autoSchedulingEligibleFrom(
    { info: shown, lastCookingPartyDate });

  const toggle = async (turnOn: boolean) => {
    if (!programSlug) return;
    if (turnOn && !picked && !hasMapped) {
      setError('Select a nearby shelter first, then turn on.');
      return;
    }
    const ok = await confirmAction(
      turnOn && on ? 'Add these shelters?'
        : turnOn ? 'Turn on invitations?'
        : 'Turn off invitations?',
      turnOn
        ? (picked
          ? `Nearby shelter: ${picked.name}. `
            + `${nearbyMappingNote(picked, shelters)} `
          : `Shelters: ${mappedNames.join(', ')}. `)
          + 'We invite only a few families at a time and '
          + 'remind you before inviting the next family. '
          + 'Invitation only: nothing is assigned until you '
          + 'accept. You can decline or ask for another date.'
        : 'No invitations will be sent automatically. '
          + 'You can turn invitations back on any time.',
      turnOn && on ? 'Add shelters'
        : turnOn ? 'Turn on' : 'Turn off');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const result = await api.setMyAutoScheduling(
        programSlug, turnOn, turnOn ? picked?.id : undefined);
      if (result.auto_scheduling) setLocalInfo(result.auto_scheduling);
      const resultMapped = mappedNamesFromResponse(
        result as Record<string, unknown>);
      const computed = picked
        ? [picked.name,
          ...nearbyShelters(picked, shelters).map((s) => s.name)]
        : [];
      const nowMapped = [...new Set([
        ...mappedNames,
        ...(resultMapped.length ? resultMapped : computed)])];
      if (turnOn) setLocalMapped(nowMapped);
      const resultOffered = result.offered_sunday
        ?? offeredSignupOf(result.auto_scheduling);
      setNotice(turnOn
        ? (on ? 'Shelters added. Volunteer invitations stay on. '
            : 'Volunteer invitations are on. ')
          + (nowMapped.length
            ? `Shelters: ${nowMapped.join(', ')}. ` : '')
          + (resultOffered
            ? `Offered Signup: ${offeredSignupText(resultOffered)}.`
            : 'No Signup offered yet.')
        : 'Volunteer invitations are off. Your family can still '
          + 'pick Signups itself.');
      await onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message
        : 'Volunteer invitations were not changed. Nothing was changed.');
    } finally { setBusy(false); }
  };

  if (!expanded) {
    if (dismissed && !on) return null;
    return (
      <Card>
        <Text style={typography.heading}>{INVITE_SERVE_TITLE}</Text>
        <Text style={typography.body}>
          {on ? 'Volunteer invitations on' : 'Volunteer invitations off'}
          {hasMapped ? ` · Shelters: ${mappedNames.join(', ')}` : ''}
        </Text>
        {!on ? (
          <Text style={typography.body}>{INVITE_SERVE_COPY}</Text>
        ) : null}
        {notice ? <Notice message={notice} tone="success" /> : null}
        {error ? <Notice message={error} tone="error" /> : null}
        {!on && hasMapped && programSlug ? (
          <Button title="Turn on invitations" loading={busy}
            onPress={() => void toggle(true)} />
        ) : null}
        <Button title={hasMapped
            ? 'Invitation details' : 'Select a nearby shelter'}
          variant="secondary" onPress={() => setExpanded(true)} />
        {!on && promptDismissalKey ? (
          <Button title="Not now" variant="secondary"
            onPress={dismissPrompt} />
        ) : null}
      </Card>
    );
  }
  return (
    <Card>
      <Text style={typography.heading}>{INVITE_SERVE_TITLE}</Text>
      <View style={styles.chipRow}>
        <Chip label={on ? 'Volunteer invitations on'
          : 'Volunteer invitations off'} selected={on} />
      </View>
      <Text style={typography.body}>{INVITE_SERVE_COPY}</Text>
      <Text style={typography.body}>
        Shelters we serve: {hasMapped
          ? mappedNames.join(', ') : 'none selected yet'}
      </Text>
      {offered && on ? (
        <Text style={typography.body}>
          Offered Signup: {offeredSignupText(offered)} — waiting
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
      {shelters.length ? (
        <NearbyShelterPicker shelters={shelters}
          selectedId={pickedId}
          onSelect={(s) => { setPickedId(s.id);
            setError(undefined); }} />
      ) : null}
      {programSlug ? (
        on ? (<>
          {picked ? (
            <Button title="Add these shelters" loading={busy}
              onPress={() => void toggle(true)} />
          ) : null}
          <Button title="Turn off invitations"
            variant="secondary" loading={busy}
            onPress={() => void toggle(false)} />
        </>) : (
          <Button title="Turn on invitations" loading={busy}
            onPress={() => void toggle(true)} />
        )
      ) : null}
      {onJoinShelter && !hasMapped ? (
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
    `Welcome messages: ${BATCH_STATUS_LABEL[batch.batch_status] ?? batch.batch_status}`,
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
    const chunk = r.chunk_number ? `Group ${r.chunk_number}: ` : '';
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
    backgroundColor: colors.dangerTint,
    borderRadius: radius.md, padding: spacing.md, gap: spacing.xs,
  },
  warningTitle: { fontSize: 17, fontWeight: '700', color: colors.danger },
  warningBody: { fontSize: 15, color: colors.text },
  lockBox: {
    backgroundColor: colors.warningTint,
    borderRadius: radius.md, padding: spacing.md, gap: spacing.xs,
  },
  lockTitle: { fontSize: 17, fontWeight: '700', color: colors.warning },
  metricGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  metricCell: {
    width: '31%', backgroundColor: colors.inputFill, borderRadius: radius.md,
    padding: spacing.sm, alignItems: 'center',
  },
  metricValue: { fontSize: 20, fontWeight: '700', color: colors.purple },
  metricLabel: { fontSize: 12, color: colors.muted, textAlign: 'center' },
});
