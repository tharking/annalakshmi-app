import React, { useEffect, useState } from 'react';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import type { MainStackParamList } from '../navigation/types';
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
  Button, Card, CheckboxRow, Chip, confirmAction, EmptyState, ErrorState,
  Loading, Notice, Screen, TextField,
} from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useAsync } from '../hooks/useAsync';
import { typography } from '../theme';
import { formatDate } from '../utils/format';

type Nav = NativeStackNavigationProp<MainStackParamList>;
const errText = (e: unknown, fallback: string) =>
  (e instanceof Error ? e.message : fallback);

/* ------------------------------------------------------------------ */
/* Welcome messages                                               */
/* ------------------------------------------------------------------ */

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

  const familyIdOf = (m: ProgramMembership) =>
    String(m.family_id ?? m.family?.id ?? '');
  const visible = members.filter((m) => {
    const name = (m.family_name ?? m.family?.name ?? '').toLowerCase();
    return familyIdOf(m) && name.includes(filter.trim().toLowerCase());
  }).slice(0, 30);

  const run = async (action: 'remove' | 'mark') => {
    if (!selected.length) {
      setError('Select at least one volunteer first.');
      return;
    }
    const ok = await confirmAction(
      action === 'remove' ? 'Remove selected volunteers?' : 'Mark selected volunteers?',
      action === 'remove'
        ? `${selected.length} selected volunteers will be removed from this program and any queued welcome cancelled. Only volunteers actually in this batch are affected; the result says how many were.`
        : `${selected.length} selected volunteers will be marked for cleanup review. Nobody is removed. Only volunteers actually in this batch are affected.`,
      action === 'remove' ? 'Remove' : 'Mark');
    if (!ok) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const updated = await api.cleanupWhatsAppBatch(
        slug, batch.id, selected, action, note.trim() || undefined);
      onBatch(updated);
      const affected = updated.cleanup_affected_family_ids?.length;
      setNotice(affected === undefined
        ? 'Cleanup recorded. Refresh to see the updated batch.'
        : affected === 0
          ? 'No selected volunteer was in this batch, so nothing changed.'
          : `${affected} volunteers ${action === 'remove' ? 'removed from the program; queued welcomes cancelled' : 'marked for cleanup review'}.`);
      if (affected) setSelected([]);
    } catch (e) {
      setError(errText(e, 'Cleanup did not go through. Nothing was changed.'));
    } finally { setBusy(false); }
  };

  if (!open) {
    return (
      <Button title="Clean up this list (remove / mark volunteers)"
        variant="secondary" onPress={() => setOpen(true)} />
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <Text style={typography.heading}>Clean up before resuming</Text>
      <Text style={typography.small}>
        Select volunteers to remove from the program (queued welcomes
        cancelled) or mark for cleanup review. Only volunteers in this
        batch are affected — the result reports the real count.
      </Text>
      <TextField label="Filter volunteers by name" value={filter}
        onChangeText={setFilter} autoCapitalize="none" />
      {visible.length === 0
        ? <Text style={typography.small}>No volunteers match.</Text>
        : visible.map((m) => {
          const fid = familyIdOf(m);
          const name = m.family_name ?? m.family?.name ?? 'Family';
          return (
            <CheckboxRow key={fid} label={name}
              description={[
                m.whatsapp_opt_in_status
                  ? `agreed to WhatsApp messages: ${m.whatsapp_opt_in_status.replace(/_/g, ' ')}` : '',
                m.whatsapp_scheduling_mode === 'manual_only'
                  ? 'manual-only' : '',
                m.membership_status && m.membership_status !== 'active'
                  ? m.membership_status : '',
              ].filter(Boolean).join(' · ') || undefined}
              value={selected.includes(fid)}
              onChange={(v) => setSelected(s => (v
                ? [...s, fid] : s.filter((x) => x !== fid)))} />
          );
        })}
      {members.length > visible.length ? (
        <Text style={typography.small}>
          Showing {visible.length} of {members.length} — filter by name
          to find the rest.
        </Text>
      ) : null}
      <TextField label="Cleanup note (optional, recorded)" value={note}
        onChangeText={setNote} multiline />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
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

function BatchCard({ slug, batch, members, onBatch, onRefresh }: {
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
        + 'blocked. Continuing sends the next batch anyway and records '
        + 'that you acknowledged the warning.',
        'Continue anyway');
      if (!ok) return;
    }
    if (earlyOverride) {
      const ok = await confirmAction(
        'Override the observation window?',
        'The next batch will send before the observation window ends, '
        + 'so replies, opt-outs and blocks from this chunk may not '
        + 'have arrived yet. Your acknowledgement and reason are '
        + 'recorded.'
        + (batch.warning_active
          ? ' This batch also has an active opt-out warning, which '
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
        `Next batch sent: ${updated.metrics.sent} sent so far, `
        + `${updated.metrics.queued} still queued. Sending pauses again `
        + 'for your review — it never auto-sends.');
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // Gate refusals carry the current batch state in the body.
        const bodyBatch = (e.body as { batch?: WhatsAppSendBatch } | undefined)
          ?.batch;
        if (bodyBatch) onBatch(bodyBatch); else onRefresh();
        setError(`${e.message} Nothing was sent. The batch state below `
          + 'is current — review it before trying again.');
      } else {
        setError(errText(e, 'Continue did not go through. Nothing was sent.'));
      }
    } finally { setBusy(false); }
  };

  const pause = async () => {
    const ok = await confirmAction(
      'Pause this batch?',
      'No more welcome messages will send from this batch until you resume it.',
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
      <Text style={typography.heading}>Welcome message group</Text>
      {batch.created_at ? (
        <Text style={typography.small}>
          Started {formatDate(batch.created_at)}
        </Text>
      ) : null}
      <BatchSummary batch={batch} onRefreshUnlock={onRefresh} />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      {canContinue ? (
        <>
          <Button
            title={gate.locked
              ? `Continue locked${gate.unlocksAt ? ` — unlocks in ${formatCountdown(gate.unlocksAt.getTime() - Date.now())}` : ''}`
              : batch.status === 'paused'
                ? `Resume — send next batch (up to ${batch.batch_size})`
                : `Continue — send next batch (up to ${batch.batch_size})`}
            loading={busy} disabled={gate.locked}
            onPress={() => void continueBatch(false)} />
          {gate.locked ? (
            <View style={{ gap: 8 }}>
              <Text style={typography.heading}>Override and continue early</Text>
              <CheckboxRow
                label="I understand I am sending before the observation window ends"
                description="Replies, opt-outs and blocks from this chunk may not have arrived yet. Sending anyway can put the WhatsApp account at risk, and this override is recorded with my name."
                value={overrideAck} onChange={setOverrideAck} />
              <TextField label="Reason for sending early (required, recorded)"
                value={overrideReason} onChangeText={setOverrideReason}
                multiline placeholder="e.g. Shelter Sunday this weekend needs these volunteers now" />
              <Button title="Override and send next batch" variant="danger"
                loading={busy}
                disabled={!overrideAck || !overrideReason.trim()}
                onPress={() => void continueBatch(true)} />
            </View>
          ) : null}
          {batch.status !== 'paused' ? (
            <Button title="Pause sending" variant="secondary"
              loading={busy} onPress={() => void pause()} />
          ) : null}
          <CleanupSection slug={slug} batch={batch} members={members}
            onBatch={onBatch} />
        </>
      ) : (
        <Text style={typography.small}>
          {batch.status === 'completed' || queued === 0
            ? 'No queued welcomes left in this batch.'
            : 'This batch cannot be continued right now.'}
        </Text>
      )}
    </Card>
  );
}

/** Organizer: staged welcome message groups. First chunk sends on
 * upload, then sending pauses for review (observation window when
 * the API reports one); the next chunk never auto-sends. */
export function WhatsAppTrialBatchesScreen() {
  const navigation = useNavigation<Nav>();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const batchesAsync = useAsync(
    () => (slug ? api.whatsappSendBatches(slug) : Promise.resolve([])), [slug]);
  const membersAsync = useAsync(
    () => (slug ? api.programMembers(slug) : Promise.resolve([])), [slug]);
  const [batches, setBatches] = useState<WhatsAppSendBatch[]>([]);
  useEffect(() => {
    if (batchesAsync.data) setBatches(batchesAsync.data);
  }, [batchesAsync.data]);

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Choose where you serve first, then this queue appears here."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  const replace = (updated: WhatsAppSendBatch) => setBatches(
    (all) => all.map((b) => (b.id === updated.id ? updated : b)));
  return (
    <Screen>
      <Text style={typography.title}>Welcome messages</Text>
      <Text style={typography.body}>
        Welcome messages for uploaded volunteers send in staged trial
        batches to protect the WhatsApp account: the first batch sends,
        then sending pauses while you review replies and opt-outs. The
        next batch never auto-sends.
      </Text>
      <Button title="Refresh batches" variant="ghost"
        onPress={() => void batchesAsync.reload()} />
      {batchesAsync.loading && batches.length === 0 ? <Loading />
        : batchesAsync.error && batches.length === 0
          ? <ErrorState message={batchesAsync.error}
              onRetry={batchesAsync.reload} />
          : batches.length === 0
            ? <EmptyState title="No welcome message groups yet"
                message="Upload volunteers who agreed to WhatsApp messages and the first welcome message group will appear here."
                actionTitle="Upload volunteers"
                onAction={() => navigation.navigate('VolunteerImport')} />
            : batches.map((batch) => (
              <BatchCard key={batch.id} slug={currentProgram.slug}
                batch={batch} members={membersAsync.data ?? []}
                onBatch={replace}
                onRefresh={() => void batchesAsync.reload()} />
            ))}
      {membersAsync.error ? (
        <Notice tone="error"
          message={`Volunteer list for cleanup could not load: ${membersAsync.error}`} />
      ) : null}
    </Screen>
  );
}

/* ------------------------------------------------------------------ */
/* Duplicate-phone merge review                                        */
/* ------------------------------------------------------------------ */

const REASON_LABEL: Record<string, string> = {
  already_in_program: 'Phone already a volunteer in this program',
  other_family: 'Phone belongs to another family',
  duplicate_in_file: 'Duplicate phone earlier in the uploaded file',
};

function DuplicateCard({ slug, review, onResolved }: {
  slug: string; review: DuplicatePhoneReview;
  onResolved: (review: DuplicatePhoneReview) => void;
}) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();

  const resolve = async (action: DuplicateReviewAction) => {
    const copy: Record<DuplicateReviewAction, [string, string, string]> = {
      merge_into_existing: [
        'Merge into the existing family?',
        'The existing family keeps its memberships and history; this '
        + 'program membership, shelter mapping and agreed to WhatsApp messages confirmation they agreed '
        + 'are applied to it. Nothing is deleted.',
        'Merge'],
      create_separate: [
        'Create a separate family?',
        'Both families will share this phone number. If that phone '
        + 'later signs up, the claim will be flagged for review '
        + 'instead of silently merged.',
        'Create separate'],
      discard: [
        'Discard this uploaded row?',
        'The uploaded row is discarded. The existing family is '
        + 'unchanged and nothing is deleted.',
        'Discard'],
    };
    const [title, message, label] = copy[action];
    if (!(await confirmAction(title, message, label))) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const updated = await api.resolveDuplicateReview(
        slug, review.id, action, note.trim() || undefined);
      setNotice(`Resolved: ${label.toLowerCase()} recorded.`);
      onResolved(updated);
    } catch (e) {
      setError(errText(e, 'That resolution did not go through.'));
    } finally { setBusy(false); }
  };

  const open = review.status === 'open';
  return (
    <Card>
      <Text style={typography.heading}>
        {review.incoming_name || review.incoming_family_name || 'Uploaded row'}
        {' · '}{review.phone}
      </Text>
      <Text style={typography.body}>
        {REASON_LABEL[review.reason] ?? review.reason}
      </Text>
      <Text style={typography.small}>
        {review.existing_family_name
          ? `Existing family: ${review.existing_family_name}. ` : ''}
        {review.incoming_email ? `Uploaded email: ${review.incoming_email}. ` : ''}
        {review.incoming_shelter_name
          ? `Shelter: ${review.incoming_shelter_name}. ` : ''}
        {review.uploaded_by_phone
          ? `Uploaded by ${review.uploaded_by_phone}. ` : ''}
        {review.created_at ? formatDate(review.created_at) : ''}
      </Text>
      <Text style={typography.small}>
        {review.opt_in_basis
          ? `WhatsApp agreed to WhatsApp messages confirmation they agreed on the row: ${review.opt_in_basis}`
          : 'No WhatsApp agreed to WhatsApp messages confirmation they agreed on this row (agreed to WhatsApp messages stays unknown).'}
      </Text>
      {open ? (
        <>
          <TextField label="Resolution note (optional, recorded)"
            value={note} onChangeText={setNote} multiline />
          {notice ? <Notice message={notice} tone="success" /> : null}
          {error ? <Notice message={error} tone="error" /> : null}
          <Button title="Merge into existing family" loading={busy}
            onPress={() => void resolve('merge_into_existing')} />
          <Button title="Create separate family" variant="secondary"
            loading={busy} onPress={() => void resolve('create_separate')} />
          <Button title="Discard uploaded row" variant="danger"
            loading={busy} onPress={() => void resolve('discard')} />
        </>
      ) : (
        <Text style={typography.small}>
          {review.status}
          {review.resolution_action
            ? ` · ${review.resolution_action.replace(/_/g, ' ')}` : ''}
          {review.resolved_by_phone ? ` · by ${review.resolved_by_phone}` : ''}
          {review.resolved_at ? ` · ${formatDate(review.resolved_at)}` : ''}
          {review.resolution_note ? ` — ${review.resolution_note}` : ''}
        </Text>
      )}
    </Card>
  );
}

/** Organizer: duplicate-phone uploads queued for merge review. */
export function DuplicateReviewsScreen() {
  const navigation = useNavigation<Nav>();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const [filter, setFilter] = useState<'open' | 'all'>('open');
  const reviewsAsync = useAsync(
    () => (slug ? api.duplicateReviews(slug, filter) : Promise.resolve([])),
    [slug, filter]);
  const [reviews, setReviews] = useState<DuplicatePhoneReview[]>([]);
  useEffect(() => { setReviews([]); }, [filter]);
  useEffect(() => {
    if (reviewsAsync.data) setReviews(reviewsAsync.data);
  }, [reviewsAsync.data]);

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Choose where you serve first, then this queue appears here."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  const onResolved = (updated: DuplicatePhoneReview) => setReviews(
    (all) => (filter === 'open'
      ? all.filter((r) => r.id !== updated.id)
      : all.map((r) => (r.id === updated.id ? updated : r))));
  return (
    <Screen>
      <Text style={typography.title}>Same phone number twice</Text>
      <Text style={typography.body}>
        Uploaded rows whose phone already belongs to a volunteer are
        queued here — never silently skipped, merged, or duplicated.
        Merge keeps the existing family and its history; nothing is
        deleted by a merge.
      </Text>
      <View style={{ flexDirection: 'row', gap: 8 }}>
        <Chip label="Open" selected={filter === 'open'}
          onPress={() => setFilter('open')} />
        <Chip label="All" selected={filter === 'all'}
          onPress={() => setFilter('all')} />
      </View>
      {reviewsAsync.loading && reviews.length === 0 ? <Loading />
        : reviewsAsync.error && reviews.length === 0
          ? <ErrorState message={reviewsAsync.error}
              onRetry={reviewsAsync.reload} />
          : reviews.length === 0
            ? <EmptyState
                title={filter === 'open'
                  ? 'No open duplicate reviews' : 'No duplicate reviews'}
                message="Duplicate-phone upload rows will appear here for your decision. Next: upload volunteers or check the volunteer list."
                actionTitle="See volunteers"
                onAction={() => navigation.navigate('Volunteers')} />
            : reviews.map((review) => (
              <DuplicateCard key={review.id} slug={currentProgram.slug}
                review={review} onResolved={onResolved} />
            ))}
    </Screen>
  );
}

/* ------------------------------------------------------------------ */
/* Claim events                                                        */
/* ------------------------------------------------------------------ */

const CLAIM_STATUS_LABEL: Record<string, string> = {
  claimed: 'Claimed', flagged: 'Flagged for review',
  link_revoked: 'Claim link revoked', cleared: 'Reviewed and cleared',
};

function ClaimCard({ slug, event, onUpdated }: {
  slug: string; event: ClaimEvent;
  onUpdated: (event: ClaimEvent) => void;
}) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [notice, setNotice] = useState<string | undefined>();

  const act = async (action: ClaimEventAction) => {
    const copy: Record<ClaimEventAction, [string, string, string]> = {
      flag: ['Flag this claim?',
        'The claim stays in place; it is marked for organizer review.',
        'Flag'],
      clear: ['Clear this claim?',
        'Marks the claim reviewed and fine. The volunteer keeps their record and history.',
        'Clear'],
      revoke_link: ['Revoke the claim link?',
        'The login is unlinked from the volunteer record pending '
        + 'review. History stays with the family, nothing is deleted, '
        + 'and the volunteer can re-claim once this is resolved.',
        'Revoke link'],
    };
    const [title, message, label] = copy[action];
    if (!(await confirmAction(title, message, label))) return;
    setBusy(true); setError(undefined); setNotice(undefined);
    try {
      const updated = await api.claimEventAction(
        slug, event.id, action, note.trim() || undefined);
      setNotice(`Recorded: ${CLAIM_STATUS_LABEL[updated.status] ?? updated.status}.`);
      onUpdated(updated);
    } catch (e) {
      setError(errText(e, 'That action did not go through.'));
    } finally { setBusy(false); }
  };

  return (
    <Card>
      <Text style={typography.heading}>
        {event.record_name || event.family_name || 'Volunteer record'}
        {' · '}{event.phone}
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Chip label={CLAIM_STATUS_LABEL[event.status] ?? event.status}
          selected={event.status === 'flagged'
            || event.status === 'link_revoked'} />
        {event.needs_review ? <Chip label="Needs review" selected /> : null}
        {event.name_mismatch ? <Chip label="Name mismatch" /> : null}
        {event.has_sensitive_history
          ? <Chip label="Sensitive history" /> : null}
      </View>
      <Text style={typography.small}>
        {event.signup_name
          ? `Name given at signup: ${event.signup_name}. ` : ''}
        {event.record_name ? `Record name: ${event.record_name}. ` : ''}
        {event.family_name ? `Family: ${event.family_name}. ` : ''}
        {event.user_name ? `Claimed by: ${event.user_name}. ` : ''}
        {event.created_at ? formatDate(event.created_at) : ''}
      </Text>
      {event.name_mismatch ? (
        <Text style={typography.body}>
          The signup name does not match the volunteer record name.
          OTP proved the phone; check this is the same person before
          clearing.
        </Text>
      ) : null}
      {event.has_sensitive_history ? (
        <Text style={typography.body}>
          This record carries service/profile history worth a second
          look. History contents are not shown here.
        </Text>
      ) : null}
      {event.review_note ? (
        <Text style={typography.small}>Review note: {event.review_note}</Text>
      ) : null}
      <TextField label="Review note (optional, recorded)" value={note}
        onChangeText={setNote} multiline />
      {notice ? <Notice message={notice} tone="success" /> : null}
      {error ? <Notice message={error} tone="error" /> : null}
      <Button title="Clear — reviewed and fine" loading={busy}
        onPress={() => void act('clear')} />
      <Button title="Flag for review" variant="secondary" loading={busy}
        onPress={() => void act('flag')} />
      <Button title="Revoke claim link" variant="danger" loading={busy}
        onPress={() => void act('revoke_link')} />
    </Card>
  );
}

/** Organizer: phone-only records claimed via OTP. Normal claims
 * need no action; mismatch/sensitive-history flags are reviewable. */
export function ClaimEventsScreen() {
  const navigation = useNavigation<Nav>();
  const { currentProgram } = useAuth();
  const slug = currentProgram?.slug;
  const eventsAsync = useAsync(
    () => (slug ? api.claimEvents(slug) : Promise.resolve([])), [slug]);
  const [events, setEvents] = useState<ClaimEvent[]>([]);
  const [filter, setFilter] = useState('all');
  useEffect(() => {
    if (eventsAsync.data) setEvents(eventsAsync.data);
  }, [eventsAsync.data]);

  if (!currentProgram) {
    return <Screen><EmptyState title="No program selected"
      message="Choose where you serve first, then this queue appears here."
      actionTitle="Choose where you serve"
      onAction={() => navigation.navigate('ProgramSelect')} /></Screen>;
  }
  const visible = events.filter((e) => {
    if (filter === 'all') return true;
    if (filter === 'needs_review') return e.needs_review;
    return e.status === filter;
  });
  const filters: [string, string][] = [
    ['all', `All (${events.length})`],
    ['needs_review',
      `Needs review (${events.filter((e) => e.needs_review).length})`],
    ['flagged', 'Flagged'], ['cleared', 'Cleared'],
    ['link_revoked', 'Link revoked'],
  ];
  return (
    <Screen>
      <Text style={typography.title}>Matched volunteer records</Text>
      <Text style={typography.body}>
        Phone-only volunteers who signed in with their phone claimed
        their existing record and history. Signing in proves the
        phone, so normal claims need no action — review only name
        mismatches or sensitive-history flags.
      </Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {filters.map(([value, label]) => (
          <Chip key={value} label={label} selected={filter === value}
            onPress={() => setFilter(value)} />
        ))}
      </View>
      {eventsAsync.loading && events.length === 0 ? <Loading />
        : eventsAsync.error && events.length === 0
          ? <ErrorState message={eventsAsync.error}
              onRetry={eventsAsync.reload} />
          : visible.length === 0
            ? <EmptyState title="No claims here"
                message="Matched volunteer records will appear here when a phone-only volunteer signs in. Next: check volunteers."
                actionTitle="See volunteers"
                onAction={() => navigation.navigate('Volunteers')} />
            : visible.map((event) => (
              <ClaimCard key={event.id} slug={currentProgram.slug}
                event={event}
                onUpdated={(updated) => setEvents((all) => all.map(
                  (e) => (e.id === updated.id ? updated : e)))} />
            ))}
    </Screen>
  );
}
