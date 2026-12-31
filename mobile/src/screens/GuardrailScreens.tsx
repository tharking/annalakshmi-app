import React, { useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import { api, ApiError } from '../api/client';
import type {
  ClaimEvent, ClaimEventAction, DuplicatePhoneReview,
  DuplicateReviewAction, ProgramMembership, WhatsAppSendBatch,
} from '../api/types';
import {
  BatchSummary, batchGate, formatCountdown,
} from '../components/guardrails';
import {
  Button, Card, CheckboxRow, Chip, confirmAction, Notice,
  ResultCount, TextField,
} from '../components/ui';
import { typography } from '../theme';
import { formatDate } from '../utils/format';

const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/* ------------------------------------------------------------------ */
/* Welcome batch card (Volunteers welcome-waiting filter)                                               */
/* ------------------------------------------------------------------ */

const BATCH_STATUS_PLAIN: Record<string, string> = {
  awaiting_review: 'waiting for your review',
  warning: 'warning — check replies first',
  paused: 'paused',
  completed: 'completed',
};
const batchLabel = (batch: WhatsAppSendBatch) => (
  `Welcome group started ${batch.created_at
    ? new Date(batch.created_at).toLocaleString() : 'earlier'}`
  + ` · ${batch.metrics.total} ${batch.metrics.total === 1
    ? 'volunteer' : 'volunteers'}`
  + ` · ${BATCH_STATUS_PLAIN[batch.status] ?? batch.status.replace(/_/g, ' ')}`
  + (batch.metrics.queued
    ? ` · ${batch.metrics.queued} still queued` : ''));

function CleanupSection({ slug, batch, members, onBatch }: {
  slug: string; batch: WhatsAppSendBatch;
  members: ProgramMembership[];
  onBatch: (batch: WhatsAppSendBatch) => void;
}) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();

  // Scope is this welcome group only. The API names its members;
  // fall back to the program list only if an older API does not,
  // and say so — the server still only affects group members.
  const memberByFamily = new Map(members.map((m) => [
    String(m.family_id ?? m.family?.id ?? ''), m]));
  const scoped = batch.items !== undefined;
  const rows = scoped
    ? (batch.items ?? []).map((item) => ({
      familyId: item.family_id,
      name: item.family_name,
      detail: [
        item.status === 'queued' ? 'welcome still queued'
          : `welcome ${item.status.replace(/_/g, ' ')}`,
        item.outcome ? `replied ${item.outcome.replace(/_/g, ' ')}` : '',
        item.cleanup_marked ? 'already marked for cleanup' : '',
        item.outcome === 'manual_only' ? 'replied MANUAL' : '',
      ].filter(Boolean).join(' · '),
    }))
    : members.flatMap((m) => {
      const fid = String(m.family_id ?? m.family?.id ?? '');
      return fid ? [{
        familyId: fid,
        name: m.family_name ?? m.family?.name ?? 'Family',
        // Volunteer invitations are off by default, so it is not a
        // distinguishing label here.
        detail: '',
      }] : [];
    });
  const matching = rows.filter((r) => r.name.toLowerCase()
    .includes(filter.trim().toLowerCase()));
  const CAP = 30;
  const visible = matching.slice(0, CAP);

  const run = async (action: 'remove' | 'mark') => {
    if (!selected.length) {
      setError('Select at least one volunteer first.');
      return;
    }
    const names = rows.filter((r) => selected.includes(r.familyId))
      .map((r) => r.name);
    const ok = await confirmAction(
      action === 'remove'
        ? `Remove ${selected.length} from the program?`
        : `Mark ${selected.length} for cleanup review?`,
      `${names.join(', ')} will be `
      + (action === 'remove'
        ? 'removed from this program and any queued welcome '
          + 'cancelled. '
        : 'marked for cleanup review. Nobody is removed. ')
      + `Only volunteers in this welcome group (${batchLabel(batch)}) `
      + 'are affected; the result says how many were.',
      action === 'remove' ? 'Remove' : 'Mark');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const updated = await api.cleanupWhatsAppBatch(
        slug, batch.id, selected, action, note.trim() || undefined);
      onBatch(updated);
      const affected = updated.cleanup_affected_family_ids?.length;
      setNotice(affected === undefined
        ? 'Cleanup recorded. Refresh to see the updated group.'
        : affected === 0
          ? 'No selected volunteer was in this group, so nothing changed.'
          : `${affected} ${affected === 1 ? 'volunteer' : 'volunteers'} `
            + (action === 'remove'
              ? 'removed from the program; queued welcomes cancelled.'
              : 'marked for cleanup review.'));
      if (affected) setSelected([]);
    } catch (e) {
      setError(errText(e, 'Cleanup did not go through. Nothing was changed.'));
    } finally { setBusy(false); }
  };

  if (!open) {
    return (
      <Button title="Clean up this group (remove / mark volunteers)"
        variant="secondary" onPress={() => setOpen(true)} />
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <Text style={typography.heading}>Clean up this welcome group</Text>
      <Text style={typography.small}>
        Scope: only the {rows.length}{' '}
        {rows.length === 1 ? 'volunteer' : 'volunteers'} in this group
        ({batchLabel(batch)}). Removing takes them out of Annalakshmi
        and cancels any queued welcome; marking only flags them for
        cleanup review.
        {scoped ? '' : ' This list could not be narrowed to the group, '
          + 'so it shows every volunteer — only group members are '
          + 'actually affected, and the result reports the real count.'}
      </Text>
      <TextField label="Filter volunteers by name" value={filter}
        onChangeText={setFilter} autoCapitalize="none" />
      <ResultCount>
        Showing {visible.length} of {matching.length} matching
        {matching.length > CAP
          ? ` (first ${CAP}) — filter by name to find the rest` : ''}
        {selected.length ? ` · ${selected.length} selected` : ''}.
      </ResultCount>
      {visible.length === 0
        ? <Text style={typography.small}>No volunteers match.</Text>
        : visible.map((r) => (
          <CheckboxRow key={r.familyId} label={r.name}
            description={r.detail || undefined}
            value={selected.includes(r.familyId)}
            onChange={(v) => setSelected((cur) => (v
              ? [...cur, r.familyId]
              : cur.filter((x) => x !== r.familyId)))} />
        ))}
      <TextField label="Cleanup note (optional, recorded)" value={note}
        onChangeText={setNote} multiline />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {!selected.length ? (
        <Text style={typography.small}>
          Select at least one volunteer above to mark or remove.
        </Text>
      ) : null}
      <Button title={`Mark ${selected.length} for cleanup review`}
        variant="secondary" loading={busy} disabled={!selected.length}
        onPress={() => void run('mark')} />
      <Button title={`Remove ${selected.length} from program`}
        variant="danger" loading={busy} disabled={!selected.length}
        onPress={() => void run('remove')} />
      <Button title="Close cleanup" variant="ghost"
        onPress={() => setOpen(false)} />
    </View>
  );
}

export function WelcomeBatchCard({ slug, batch, members, onBatch, onRefresh }: {
  slug: string; batch: WhatsAppSendBatch;
  members: ProgramMembership[];
  onBatch: (batch: WhatsAppSendBatch) => void;
  onRefresh: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | undefined>();
  const [error, setError] = useState<string | undefined>();
  const [overrideAck, setOverrideAck] = useState(false);
  const [overrideReason, setOverrideReason] = useState('');
  const [, setTick] = useState(0);

  const gate = batchGate(batch);
  const queued = batch.metrics.queued;
  const canContinue = batch.status !== 'completed' && queued > 0;

  // Re-render as the unlock time approaches so the countdown and the
  // disabled Continue state stay honest without a manual refresh.
  useEffect(() => {
    if (!gate.locked) return undefined;
    const timer = setInterval(() => setTick((t) => t + 1), 30000);
    return () => clearInterval(timer);
  }, [gate.locked]);

  const continueBatch = async (earlyOverride: boolean) => {
    if (batch.warning_active && !earlyOverride) {
      const ok = await confirmAction(
        'Continue past the opt-out warning?',
        'Program opt-outs/STOPs in this trial are above the threshold. '
        + 'Clean the list first, or the WhatsApp account might get '
        + 'blocked. Continuing sends the next group anyway and records '
        + 'that you acknowledged the warning.',
        'Continue anyway');
      if (!ok) return;
    }
    if (earlyOverride) {
      const ok = await confirmAction(
        'Override the observation window?',
        'The next group will send before the observation window ends, '
        + 'so replies, opt-outs and blocks from this group may not '
        + 'have arrived yet. Your acknowledgement and reason are '
        + 'recorded.'
        + (batch.warning_active
          ? ' This group also has an active opt-out warning, which '
            + 'you are acknowledging at the same time — both gates '
            + 'must be satisfied to continue.'
          : ''),
        'Override and send');
      if (!ok) return;
    }
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const updated = await api.continueWhatsAppBatch(slug, batch.id, {
        confirm: batch.warning_active || earlyOverride,
        earlyOverride,
        overrideReason: overrideReason.trim(),
      });
      onBatch(updated);
      setOverrideAck(false); setOverrideReason('');
      setNotice(
        `Next group sent: ${updated.metrics.sent} sent so far, `
        + `${updated.metrics.queued} still queued. Sending pauses again `
        + 'for your review — it never auto-sends.');
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // Gate refusals carry the current batch state in the body.
        const bodyBatch = (e.body as { batch?: WhatsAppSendBatch } | undefined)
          ?.batch;
        if (bodyBatch) onBatch(bodyBatch); else onRefresh();
        setError(`${e.message} Nothing was sent. The group state below `
          + 'is current — review it before trying again.');
      } else {
        setError(errText(e, 'Continue did not go through. Nothing was sent.'));
      }
    } finally { setBusy(false); }
  };

  const pause = async () => {
    const ok = await confirmAction(
      'Pause this group?',
      'No more welcome messages will send from this group until you resume it.',
      'Pause');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      onBatch(await api.pauseWhatsAppBatch(slug, batch.id));
      setNotice('Batch paused. Resume it here when the list is ready.');
    } catch (e) {
      setError(errText(e, 'Pause did not go through.'));
    } finally { setBusy(false); }
  };

  return (
    <Card>
      <Text style={typography.heading}>{batchLabel(batch)}</Text>
      <BatchSummary batch={batch} onRefreshUnlock={onRefresh} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {canContinue ? (
        <>
          <Button
            title={gate.locked
              ? `Continue locked${gate.unlocksAt ? ` — unlocks in ${formatCountdown(gate.unlocksAt.getTime() - Date.now())}` : ''}`
              : batch.status === 'paused'
                ? `Resume — send next group (up to ${batch.batch_size})`
                : `Continue — send next group (up to ${batch.batch_size})`}
            loading={busy} disabled={gate.locked}
            onPress={() => void continueBatch(false)} />
          {gate.locked ? (
            <View style={{ gap: 8 }}>
              <Text style={typography.heading}>Override and continue early</Text>
              <CheckboxRow
                label="I understand I am sending before the observation window ends"
                description="Replies, opt-outs and blocks from this group may not have arrived yet. Sending anyway can put the WhatsApp account at risk, and this override is recorded with my name."
                value={overrideAck} onChange={setOverrideAck} />
              <TextField required label="Reason for sending early (required, recorded)"
                value={overrideReason} onChangeText={setOverrideReason}
                multiline placeholder="e.g. Shelter Signup this weekend needs these volunteers now" />
              <Button title="Override and send next group" variant="danger"
                loading={busy}
                disabled={!overrideAck || !overrideReason.trim()}
                onPress={() => void continueBatch(true)} />
            </View>
          ) : null}
          {batch.status !== 'paused' ? (
            <Button title="Pause sending" variant="secondary"
              loading={busy} onPress={() => void pause()} />
          ) : null}
        </>
      ) : (
        <Text style={typography.small}>
          {batch.status === 'completed' || queued === 0
            ? 'No queued welcomes left in this group.'
            : 'This group cannot be continued right now.'}
        </Text>
      )}
      {/* Cleanup stays available on paused/completed groups too:
          marking or removing a stale volunteer is still useful
          after the welcomes have gone out. */}
      <CleanupSection slug={slug} batch={batch} members={members}
        onBatch={onBatch} />
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Duplicate-phone merge review                                        */
/* ------------------------------------------------------------------ */

const REASON_LABEL: Record<string, string> = {
  already_in_program: 'This phone already belongs to a volunteer here',
  other_family: 'This phone belongs to another family',
  duplicate_in_file: 'This phone appears twice in the uploaded file',
};
const RESOLUTION_LABEL: Record<string, string> = {
  merge_into_existing: 'merged into the existing family',
  create_separate: 'kept as a separate family sharing the phone',
  discard: 'uploaded row discarded',
};
const duplicateStatus = (review: DuplicatePhoneReview) => (
  review.status === 'open' ? 'Waiting for your decision'
    : `Done — ${RESOLUTION_LABEL[review.resolution_action ?? '']
      ?? (review.status === 'discarded'
        ? 'uploaded row discarded' : 'resolved')}`);

export function DuplicateReviewCard({ slug, review, onResolved }: {
  slug: string; review: DuplicatePhoneReview;
  onResolved: (review: DuplicatePhoneReview, message: string) => void;
}) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const incoming = review.incoming_name || review.incoming_family_name
    || 'the uploaded row';
  const existing = review.existing_family_name || 'the existing family';

  const resolve = async (action: DuplicateReviewAction) => {
    const copy: Record<DuplicateReviewAction, [string, string, string]> = {
      merge_into_existing: [
        `Merge ${incoming} into ${existing}?`,
        `${existing} keeps its memberships and history. This `
        + 'program membership, shelter mapping and the record that '
        + 'they agreed to WhatsApp messages are applied to it. '
        + 'Nothing is deleted.',
        'Merge'],
      create_separate: [
        `Keep ${incoming} as a separate family?`,
        `Both families will share ${review.phone}. If that phone `
        + 'later signs up, it will be flagged for your review '
        + 'instead of being merged automatically.',
        'Create separate'],
      discard: [
        `Discard the uploaded row for ${incoming}?`,
        `The uploaded row is discarded. ${existing} is unchanged `
        + 'and nothing is deleted.',
        'Discard'],
    };
    const [title, message, label] = copy[action];
    if (!(await confirmAction(title, message, label))) return;
    setBusy(true); setError(undefined);
    try {
      const updated = await api.resolveDuplicateReview(
        slug, review.id, action, note.trim() || undefined);
      // The card leaves the waiting list, so the success notice
      // lives on the screen, not inside this card.
      onResolved(updated,
        `Done: ${incoming} — ${RESOLUTION_LABEL[action]}.`);
    } catch (e) {
      setError(errText(e, 'That resolution did not go through.'));
    } finally { setBusy(false); }
  };

  const open = review.status === 'open';
  return (
    <Card>
      <Text style={typography.heading}>
        {incoming} · {review.phone}
      </Text>
      <Chip label={duplicateStatus(review)} selected={open} />
      <Text style={typography.body}>
        {REASON_LABEL[review.reason] ?? review.reason.replace(/_/g, ' ')}
      </Text>
      <Text style={typography.small}>
        {review.existing_family_name
          ? `Existing family: ${review.existing_family_name}. ` : ''}
        {review.incoming_shelter_name
          ? `Shelter: ${review.incoming_shelter_name}. ` : ''}
        {review.uploaded_by_phone
          ? `Uploaded by ${review.uploaded_by_phone}. ` : ''}
        {review.created_at ? formatDate(review.created_at) : ''}
      </Text>
      {open ? (
        <>
          <TextField label="Decision note (optional, recorded)"
            value={note} onChangeText={setNote} multiline />
          {error ? <Notice message={error} tone="error" /> : null}
          {/* Equal weight: no resolution is pushed as the default. */}
          <Button title={`Merge into ${existing}`} variant="secondary"
            loading={busy}
            onPress={() => void resolve('merge_into_existing')} />
          <Button title="Create a separate family" variant="secondary"
            loading={busy} onPress={() => void resolve('create_separate')} />
          <Button title="Discard the uploaded row" variant="secondary"
            loading={busy} onPress={() => void resolve('discard')} />
        </>
      ) : (
        <Text style={typography.small}>
          {duplicateStatus(review)}
          {review.resolved_by_phone ? ` · by ${review.resolved_by_phone}` : ''}
          {review.resolved_at ? ` · ${formatDate(review.resolved_at)}` : ''}
          {review.resolution_note ? ` — ${review.resolution_note}` : ''}
        </Text>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Claim events                                                        */
/* ------------------------------------------------------------------ */

const CLAIM_STATUS_LABEL: Record<string, string> = {
  claimed: 'Signed in and matched',
  flagged: 'Marked for a check',
  link_revoked: 'Sign-in link turned off',
  cleared: 'Checked — fine',
};

export function ClaimEventCard({ slug, event, onUpdated }: {
  slug: string; event: ClaimEvent;
  onUpdated: (event: ClaimEvent, message: string) => void;
}) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const who = event.record_name || event.family_name
    || 'this volunteer record';

  const act = async (action: ClaimEventAction) => {
    const copy: Record<ClaimEventAction, [string, string, string]> = {
      flag: [`Mark ${who} for a check?`,
        'They keep their record and can still sign in. This only '
        + 'marks it so an organizer looks again.',
        'Mark for a check'],
      clear: [`Mark ${who} as checked and fine?`,
        'This says you looked and it is the same person. They keep '
        + 'their record, history and sign-in.',
        'Checked — fine'],
      revoke_link: [`Turn off the sign-in link for ${who}?`,
        'Their login is unlinked from this volunteer record while '
        + 'you check. History stays with the family, nothing is '
        + 'deleted, and they can sign in again once this is sorted.',
        'Turn off sign-in link'],
    };
    const [title, message, label] = copy[action];
    if (!(await confirmAction(title, message, label))) return;
    setBusy(true); setError(undefined);
    try {
      const updated = await api.claimEventAction(
        slug, event.id, action, note.trim() || undefined);
      onUpdated(updated,
        `${who}: ${CLAIM_STATUS_LABEL[updated.status] ?? updated.status}.`);
    } catch (e) {
      setError(errText(e, 'That action did not go through.'));
    } finally { setBusy(false); }
  };

  // Actions follow the state: a normal match needs nothing, a
  // checked record is done, and a turned-off link cannot be
  // "cleared" back on from here. For a marked record, clearing is
  // never the pushed primary action.
  const needsCheck = event.needs_review && event.status === 'claimed';
  const marked = event.status === 'flagged';
  const done = event.status === 'cleared';
  const linkOff = event.status === 'link_revoked';
  return (
    <Card>
      <Text style={typography.heading}>
        {who} · {event.phone}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={CLAIM_STATUS_LABEL[event.status]
          ?? event.status.replace(/_/g, ' ')}
          selected={marked || linkOff} />
        {event.needs_review && !marked
          ? <Chip label="Needs a check" selected /> : null}
        {event.name_mismatch ? <Chip label="Name does not match" /> : null}
        {event.has_sensitive_history
          ? <Chip label="Has past service to check" /> : null}
      </View>
      <Text style={typography.small}>
        {event.signup_name
          ? `Name given at sign-up: ${event.signup_name}. ` : ''}
        {event.record_name ? `Name on the old record: ${event.record_name}. ` : ''}
        {event.family_name ? `Family: ${event.family_name}. ` : ''}
        {event.user_name ? `Signed in as: ${event.user_name}. ` : ''}
        {event.created_at ? formatDate(event.created_at) : ''}
      </Text>
      {event.name_mismatch ? (
        <Text style={typography.body}>
          The sign-up name does not match the name on the old record.
          The WhatsApp code proved they hold this phone; check this
          is the same person before marking it fine.
        </Text>
      ) : null}
      {event.has_sensitive_history ? (
        <Text style={typography.body}>
          This record has past service and profile details worth a
          second look. Those details are not shown here.
        </Text>
      ) : null}
      {event.review_note ? (
        <Text style={typography.small}>Check note: {event.review_note}</Text>
      ) : null}
      {done ? (
        <Text style={typography.body}>
          Checked and fine. Nothing more to do here.
        </Text>
      ) : linkOff ? (
        <Text style={typography.body}>
          Sign-in link is turned off. Their history stays with the
          family; they can sign in again with this phone once you
          have checked who they are. Marking this fine here would
          not turn the link back on, so there is no button for that.
        </Text>
      ) : (
        <>
          {!needsCheck && !marked ? (
            <Text style={typography.body}>
              Normal match — no action needed. Only mark it if
              something looks wrong.
            </Text>
          ) : null}
          <TextField label="Check note (optional, recorded)" value={note}
            onChangeText={setNote} multiline />
          {error ? <Notice message={error} tone="error" /> : null}
          {needsCheck ? (
            <Button title="Mark for a check" loading={busy}
              onPress={() => void act('flag')} />
          ) : null}
          {needsCheck || marked ? (
            <Button title="Checked — this is fine" variant="secondary"
              loading={busy} onPress={() => void act('clear')} />
          ) : null}
          {!marked && !needsCheck ? (
            <Button title="Mark for a check" variant="secondary"
              loading={busy} onPress={() => void act('flag')} />
          ) : null}
          <Button title="Turn off sign-in link" variant="danger"
            loading={busy} onPress={() => void act('revoke_link')} />
        </>
      )}
    </Card>
  );
}

