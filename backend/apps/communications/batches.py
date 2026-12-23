"""Staged trial sending for uploaded volunteer lists.

Welcome messages are queued per program and sent in chunks
(default 10, per-program configurable): the first trial chunk goes
out on upload, then sending pauses. Two gates guard every Continue:

- Observation window: after a chunk is dispatched, Continue stays
  locked for the program's window (default 24h, channel-config
  ``whatsapp_trial_observation_hours``; 0 disables the window) so
  replies/opt-outs can surface. An early override is possible only
  with explicit acknowledgement plus a reason, audit-logged with
  who/when/reason.
- Per-chunk warning: each chunk is judged on its own metrics;
  cumulative totals never dilute or clear a bad chunk's warning.
  By default a chunk of 10 warns on any block/report signal, 2+
  program opt-outs/STOPs, or 3+ invalid numbers, plus the legacy
  percent trigger (program opt-out/STOP rate strictly above the
  configured percent, default 25%). Count thresholds are
  per-program configurable; a count of 0 disables that trigger.
  Continuing past an active warning requires explicit confirmation,
  audit-logged. A warning, once raised for a chunk, stays on the
  batch (each later Continue re-acknowledges it) until the batch
  completes; later clean chunks do not clear it.

Trial selection ordering: queued volunteers who have served in this
program go first, most recently active (latest verified
``ServiceRecord.service_date`` at this program's shelters) first;
volunteers with no last-served date follow. Ties break stably by
queue order (item created_at, then id), so the most recently active
are the trial canaries and stale numbers surface last.

The next chunk never auto-sends. Metrics per batch and per chunk:
sent, delivered, read, replies, stay / manual-only / program
opt-outs, STOPs, blocks/reports, invalid numbers. The console
provider simulates delivery; in production delivered/read/invalid
arrive as webhook statuses (record_delivery_status) and replies via
the inbound keyword handler (record_reply).

Gate settings are snapshotted onto the batch at creation, so later
channel-config edits apply to new batches, never retroactively to
an in-flight one.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Max, Q
from django.utils import timezone

from apps.core.utils import normalize_phone

from .models import (
    NotificationLog,
    WhatsAppSendBatch,
    WhatsAppSendBatchChunk,
    WhatsAppSendBatchEvent,
    WhatsAppSendBatchItem,
)
from .optin import adult_contact, can_send_business_message, get_opt_in, send_welcome

ACTIVE_STATUSES = (WhatsAppSendBatch.Status.AWAITING_REVIEW,
                   WhatsAppSendBatch.Status.WARNING,
                   WhatsAppSendBatch.Status.PAUSED)

DEFAULT_GATES = {
    "batch_size": 10,
    "opt_out_threshold_percent": 25,
    "observation_window_hours": 24,
    "block_report_threshold_count": 1,
    "opt_out_threshold_count": 2,
    "invalid_threshold_count": 3,
}


class BatchError(Exception):
    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def _config_values(program):
    """Gate settings from channel config (defaults when unconfigured)."""
    from apps.programs.models import ProgramChannelConfig

    config = ProgramChannelConfig.objects.filter(program=program).first()
    if config is None:
        return dict(DEFAULT_GATES)
    return {
        "batch_size": max(1, config.whatsapp_trial_batch_size or 10),
        "opt_out_threshold_percent":
            config.whatsapp_trial_opt_out_threshold_percent,
        "observation_window_hours":
            config.whatsapp_trial_observation_hours,
        "block_report_threshold_count":
            config.whatsapp_trial_block_report_threshold_count,
        "opt_out_threshold_count":
            config.whatsapp_trial_opt_out_threshold_count,
        "invalid_threshold_count":
            config.whatsapp_trial_invalid_threshold_count,
    }


def _event(batch, action, actor=None, detail=""):
    return WhatsAppSendBatchEvent.objects.create(
        batch=batch, action=action, actor=actor, detail=detail[:2000])


def active_batch(program):
    return WhatsAppSendBatch.objects.filter(
        program=program, kind=WhatsAppSendBatch.Kind.WELCOME,
        status__in=ACTIVE_STATUSES).order_by("created_at").first()


def _metrics(items):
    outcome = WhatsAppSendBatchItem.Outcome
    return {
        "total": len(items),
        "queued": sum(i.status == WhatsAppSendBatchItem.Status.QUEUED
                      for i in items),
        "sent": sum(i.sent_at is not None for i in items),
        "delivered": sum(i.delivered_at is not None for i in items),
        "read": sum(i.read_at is not None for i in items),
        "replies": sum(i.replied_at is not None for i in items),
        "stay": sum(i.outcome == outcome.STAY for i in items),
        "manual_only": sum(i.outcome == outcome.MANUAL_ONLY for i in items),
        "program_opt_outs": sum(
            i.outcome == outcome.PROGRAM_OPT_OUT for i in items),
        "stops": sum(i.outcome == outcome.STOP for i in items),
        "blocks_reports": sum(
            i.outcome == outcome.BLOCK_REPORT for i in items),
        "invalid_numbers": sum(
            i.status == WhatsAppSendBatchItem.Status.INVALID
            for i in items),
    }


def _warning_reasons(batch, chunk_number, metrics):
    """Warning triggers for ONE chunk, judged on its own metrics."""
    reasons = []
    negative = metrics["program_opt_outs"] + metrics["stops"]

    def add(code, message, count, threshold):
        reasons.append({
            "code": code, "chunk_number": chunk_number,
            "message": message, "count": count, "threshold": threshold,
        })

    threshold = batch.block_report_threshold_count
    if threshold and metrics["blocks_reports"] >= threshold:
        add("block_report_threshold",
            f"Chunk {chunk_number}: {metrics['blocks_reports']} "
            f"block/report signal(s) (threshold {threshold}).",
            metrics["blocks_reports"], threshold)
    threshold = batch.opt_out_threshold_count
    if threshold and negative >= threshold:
        add("program_opt_out_threshold",
            f"Chunk {chunk_number}: {negative} program opt-out(s)/"
            f"STOP(s) (threshold {threshold}).",
            negative, threshold)
    threshold = batch.invalid_threshold_count
    if threshold and metrics["invalid_numbers"] >= threshold:
        add("invalid_number_threshold",
            f"Chunk {chunk_number}: {metrics['invalid_numbers']} "
            f"invalid number(s) (threshold {threshold}).",
            metrics["invalid_numbers"], threshold)
    # Legacy percent trigger, kept for compatibility and now also
    # evaluated per chunk (rate strictly above the threshold).
    if metrics["sent"]:
        rate = 100 * negative / metrics["sent"]
        if rate > batch.opt_out_threshold_percent:
            add("opt_out_rate_threshold",
                f"Chunk {chunk_number}: {negative} of "
                f"{metrics['sent']} sent ({rate:.0f}%) opted out of "
                f"the program or replied STOP, above the "
                f"{batch.opt_out_threshold_percent}% threshold.",
                negative, batch.opt_out_threshold_percent)
    return reasons


def observation_unlock_at(batch):
    """When Continue unlocks after the latest chunk (None if no
    chunk has been dispatched or the window is disabled)."""
    if not batch.observation_window_hours:
        return None
    base = batch.last_chunk_sent_at or batch.trial_sent_at
    if base is None:
        return None
    return base + timedelta(hours=batch.observation_window_hours)


def observation_locked(batch, now=None):
    """True while the observation window is still running and
    queued messages remain to send."""
    unlock = observation_unlock_at(batch)
    if unlock is None or not batch.queued_count:
        return False
    return (now or timezone.now()) < unlock


def recompute_metrics(batch):
    """Refresh batch + per-chunk counters and warning state.

    Warning state is the union of per-chunk warnings: a bad chunk
    keeps the batch warning active even if later chunks are clean
    and cumulative rates fall. Returns batch.
    """
    items = list(batch.items.all())
    metrics = _metrics(items)
    batch.total_count = metrics["total"]
    batch.queued_count = metrics["queued"]
    batch.sent_count = metrics["sent"]
    batch.delivered_count = metrics["delivered"]
    batch.read_count = metrics["read"]
    batch.reply_count = metrics["replies"]
    batch.stay_count = metrics["stay"]
    batch.manual_only_count = metrics["manual_only"]
    batch.program_opt_out_count = metrics["program_opt_outs"]
    batch.stop_count = metrics["stops"]
    batch.block_report_count = metrics["blocks_reports"]
    batch.invalid_count = metrics["invalid_numbers"]

    previous = {(r.get("chunk_number"), r.get("code"))
                for r in (batch.warning_reasons or [])}
    reasons = []
    chunks = {c.id: c for c in batch.chunks.all()}
    by_chunk = {}
    for item in items:
        if item.chunk_id is not None:
            by_chunk.setdefault(item.chunk_id, []).append(item)
    for chunk in sorted(chunks.values(), key=lambda c: c.number):
        chunk_items = by_chunk.get(chunk.id, [])
        cm = _metrics(chunk_items)
        chunk.item_count = cm["total"]
        chunk.sent_count = cm["sent"]
        chunk.delivered_count = cm["delivered"]
        chunk.read_count = cm["read"]
        chunk.reply_count = cm["replies"]
        chunk.stay_count = cm["stay"]
        chunk.manual_only_count = cm["manual_only"]
        chunk.program_opt_out_count = cm["program_opt_outs"]
        chunk.stop_count = cm["stops"]
        chunk.block_report_count = cm["blocks_reports"]
        chunk.invalid_count = cm["invalid_numbers"]
        chunk.warning_reasons = _warning_reasons(batch, chunk.number, cm)
        chunk.warning_active = bool(chunk.warning_reasons)
        chunk.save()
        reasons.extend(chunk.warning_reasons)
    # Legacy sent items with no chunk row (pre-chunk batches are
    # backfilled by migration; this is belt-and-braces) are judged
    # together as chunk 0 rather than ignored.
    legacy = [i for i in items
              if i.chunk_id is None and i.sent_at is not None]
    if legacy:
        reasons.extend(_warning_reasons(batch, 0, _metrics(legacy)))

    batch.warning_reasons = reasons
    batch.warning_active = bool(reasons)
    if batch.warning_active:
        batch.warning_message = (
            " ".join(r["message"] for r in reasons)
            + " Clean the list before sending more, or the WhatsApp "
              "account might get blocked.")
        if batch.queued_count and batch.status not in (
                WhatsAppSendBatch.Status.PAUSED,
                WhatsAppSendBatch.Status.COMPLETED):
            batch.status = WhatsAppSendBatch.Status.WARNING
    else:
        batch.warning_message = ""
        if batch.status == WhatsAppSendBatch.Status.WARNING:
            batch.status = WhatsAppSendBatch.Status.AWAITING_REVIEW
    if not batch.queued_count and batch.trial_sent_at is not None and \
            batch.status != WhatsAppSendBatch.Status.PAUSED:
        batch.status = WhatsAppSendBatch.Status.COMPLETED
    batch.save()
    new_reasons = [r for r in reasons
                   if (r["chunk_number"], r["code"]) not in previous]
    if new_reasons:
        _event(batch, "warning_raised",
               detail=" ".join(r["message"] for r in new_reasons))
    return batch


def _send_item(item):
    """Send one queued welcome, re-checking policy at send time."""
    batch, family = item.batch, item.family
    member, _ = adult_contact(family)
    if member is not None:
        item.phone = member.phone
    allowed, reason, _ = can_send_business_message(
        batch.program, family, phone=item.phone, welcome=True)
    if member is None or not allowed:
        item.status = WhatsAppSendBatchItem.Status.BLOCKED
        item.cleanup_note = reason or "minor_no_adult_contact"
        item.save(update_fields=["phone", "status", "cleanup_note",
                                 "updated_at"])
        return item
    log = send_welcome(batch.program, family)
    if log is None:  # welcome already sent outside the batch
        item.status = WhatsAppSendBatchItem.Status.DELIVERED
        item.sent_at = item.delivered_at = timezone.now()
    else:
        item.notification_log = log
        item.provider_message_id = log.provider_message_id or ""
        if log.status == NotificationLog.Status.BLOCKED:
            item.status = WhatsAppSendBatchItem.Status.BLOCKED
        elif log.status == NotificationLog.Status.FAILED:
            item.sent_at = timezone.now()
            item.status = (WhatsAppSendBatchItem.Status.INVALID
                           if "invalid" in (log.error or "").lower()
                           else WhatsAppSendBatchItem.Status.FAILED)
        elif log.status == NotificationLog.Status.DEV:
            # Console provider simulates delivery.
            item.sent_at = item.delivered_at = timezone.now()
            item.status = WhatsAppSendBatchItem.Status.DELIVERED
        else:
            item.sent_at = timezone.now()
            item.status = WhatsAppSendBatchItem.Status.SENT
    item.save()
    return item


def _queued_in_trial_order(batch):
    """Queued items, most recently active volunteers first.

    Recency is the family's latest verified service date at this
    program's shelters; families with no last-served date go last.
    Stable tie-break: queue order (created_at, then id).
    """
    return (batch.items.filter(
                status=WhatsAppSendBatchItem.Status.QUEUED)
            .select_related("family")
            .annotate(last_served=Max(
                "family__service_records__service_date",
                filter=Q(
                    family__service_records__verified=True,
                    family__service_records__shelter__program=batch.program)))
            .order_by(F("last_served").desc(nulls_last=True),
                      "created_at", "id"))


def _send_chunk(batch, actor=None):
    items = list(_queued_in_trial_order(batch)[:batch.batch_size])
    if items:
        now = timezone.now()
        number = (batch.chunks.aggregate(m=Max("number"))["m"] or 0) + 1
        chunk = WhatsAppSendBatchChunk.objects.create(
            batch=batch, number=number, sent_at=now)
        for item in items:
            item.chunk = chunk
            item.save(update_fields=["chunk", "updated_at"])
            _send_item(item)
        batch.last_chunk_sent_at = now
        if batch.trial_sent_at is None:
            batch.trial_sent_at = now
        batch.save(update_fields=["trial_sent_at", "last_chunk_sent_at",
                                  "updated_at"])
        unlock = observation_unlock_at(batch)
        _event(batch, "chunk_sent", actor=actor,
               detail=f"Sent chunk {number} ({len(items)} welcome "
                      f"message(s), most recently active first)."
                      + (f" Observation window until "
                         f"{unlock.isoformat()}." if unlock else ""))
    return recompute_metrics(batch)


def start_trial_batch(program, actor=None):
    """Send the first trial chunk of a newly-created batch (called
    once at the end of a list upload, after every row is queued).
    No-op when a batch is already awaiting supervisor review."""
    batch = active_batch(program)
    if batch is None or batch.trial_sent_at is not None:
        return batch
    return _send_chunk(batch, actor=actor)


@transaction.atomic
def enqueue_welcome(program, family, actor=None, defer_trial=False):
    """Queue a volunteer's welcome in the program's staged batch.

    The first chunk of a new batch sends immediately (the trial);
    further welcomes queue behind supervisor review. Volunteers who
    may not be messaged (opted-out/minor-only) are not queued —
    send_welcome logs the blocked attempt instead. Unknown
    families are queued: the welcome is their opt-in notice.
    Returns the batch item, or None when no welcome is due.
    """
    record = get_opt_in(program, family)
    if record is not None and record.intro_sent_at is not None:
        return None
    member, minor_only = adult_contact(family)
    if member is None:
        send_welcome(program, family)  # blocked log for visibility
        return None
    allowed, _, _ = can_send_business_message(
        program, family, phone=member.phone, welcome=True)
    if not allowed:
        send_welcome(program, family)
        return None
    batch = active_batch(program)
    created = False
    if batch is None:
        gates = _config_values(program)
        batch = WhatsAppSendBatch.objects.create(
            program=program, created_by=actor, **gates)
        created = True
        _event(batch, "created", actor=actor,
               detail=f"Trial chunk of {gates['batch_size']}; "
                      f"observation window "
                      f"{gates['observation_window_hours']}h; per-chunk "
                      f"warning thresholds: block/report "
                      f"{gates['block_report_threshold_count']}, program "
                      f"opt-out/STOP {gates['opt_out_threshold_count']}, "
                      f"invalid {gates['invalid_threshold_count']}, "
                      f"opt-out rate >"
                      f"{gates['opt_out_threshold_percent']}%.")
    item, item_created = WhatsAppSendBatchItem.objects.get_or_create(
        batch=batch, family=family, defaults={"phone": member.phone})
    if not item_created and item.status != \
            WhatsAppSendBatchItem.Status.QUEUED:
        return item
    if created and not defer_trial:
        _send_chunk(batch, actor=actor)
    else:
        recompute_metrics(batch)
    item.refresh_from_db()
    return item


@transaction.atomic
def continue_batch(batch, actor, confirm=False,
                   override_acknowledged=False, override_reason=""):
    """Supervisor explicitly sends the next chunk after review.

    Gates, both audit-logged: past an active per-chunk warning this
    requires confirm=True; inside the observation window it requires
    override_acknowledged=True plus a non-empty override_reason.
    Either gate alone is not enough when both apply.
    """
    batch = WhatsAppSendBatch.objects.select_for_update().get(pk=batch.pk)
    recompute_metrics(batch)
    if batch.status == WhatsAppSendBatch.Status.COMPLETED or \
            not batch.queued_count:
        raise BatchError("This batch has no queued messages left.",
                         code="batch_completed")
    locked = observation_locked(batch)
    unlock = observation_unlock_at(batch)
    override_reason = (override_reason or "").strip()
    if batch.warning_active and not confirm:
        message = (
            batch.warning_message + " Review/clean the list, then "
            "continue with confirm=true to send the next chunk anyway.")
        if locked:
            message += (
                f" The observation window is also locked until "
                f"{unlock.isoformat()}; sending before then also "
                f"requires override_observation_window=true and an "
                f"override_reason.")
        raise BatchError(message, status=409,
                         code="warning_confirmation_required")
    if locked and not (override_acknowledged and override_reason):
        if override_acknowledged or override_reason:
            raise BatchError(
                "Overriding the observation window early requires "
                "both explicit acknowledgement "
                "(override_observation_window=true) and a reason "
                "(override_reason). The window unlocks at "
                f"{unlock.isoformat()}.",
                status=409,
                code="observation_override_requires_acknowledgement_"
                     "and_reason")
        raise BatchError(
            "Continue is locked during the observation window after "
            f"the last chunk; it unlocks at {unlock.isoformat()}. "
            "To send early, explicitly acknowledge the override "
            "(override_observation_window=true) and give an "
            "override_reason; the override is audit-logged.",
            status=409, code="observation_window_locked")
    now = timezone.now()
    if batch.warning_active and confirm:
        batch.warning_acknowledged_by = actor
        batch.warning_acknowledged_at = now
        _event(batch, "warning_acknowledged", actor=actor,
               detail=batch.warning_message)
    if locked:
        batch.observation_override_by = actor
        batch.observation_override_at = now
        batch.observation_override_reason = override_reason[:2000]
        _event(batch, "observation_window_overridden", actor=actor,
               detail=f"Early override before unlock "
                      f"{unlock.isoformat()}. Reason: {override_reason}")
    batch.last_continued_by = actor
    batch.last_continued_at = now
    batch.status = WhatsAppSendBatch.Status.AWAITING_REVIEW
    batch.save(update_fields=["warning_acknowledged_by",
                              "warning_acknowledged_at",
                              "observation_override_by",
                              "observation_override_at",
                              "observation_override_reason",
                              "last_continued_by", "last_continued_at",
                              "status", "updated_at"])
    _event(batch, "continued", actor=actor,
           detail="Supervisor continued after review"
                  + (" past an active warning" if confirm else "")
                  + (" with an early observation-window override."
                     if locked else "."))
    return _send_chunk(batch, actor=actor)


@transaction.atomic
def pause_batch(batch, actor):
    if batch.status == WhatsAppSendBatch.Status.COMPLETED:
        raise BatchError("This batch is already completed.",
                         code="batch_completed")
    batch.status = WhatsAppSendBatch.Status.PAUSED
    batch.paused_by = actor
    batch.paused_at = timezone.now()
    batch.save(update_fields=["status", "paused_by", "paused_at",
                              "updated_at"])
    _event(batch, "paused", actor=actor)
    return batch


@transaction.atomic
def cleanup_batch(batch, family_ids, action, actor, note=""):
    """Clean the list before resuming: remove volunteers from the
    program (membership removed, queued welcomes cancelled) or mark
    them for cleanup review. Audit-logged."""
    if action not in ("remove", "mark"):
        raise BatchError("action must be 'remove' or 'mark'.",
                         code="invalid_action")
    items = batch.items.filter(family_id__in=family_ids) \
        .select_related("family")
    affected = []
    for item in items:
        if action == "remove":
            from .optin import _set_membership_active

            _set_membership_active(batch.program, item.family, False,
                                   actor, "batch_cleanup_remove")
            if item.status == WhatsAppSendBatchItem.Status.QUEUED:
                item.status = WhatsAppSendBatchItem.Status.CANCELLED
            item.cleanup_marked = True
        else:
            item.cleanup_marked = True
        if note:
            item.cleanup_note = note[:2000]
        item.save()
        affected.append(str(item.family_id))
    _event(batch, f"cleanup_{action}", actor=actor,
           detail=f"{action}: {len(affected)} volunteer(s). {note}"[:2000])
    recompute_metrics(batch)
    return affected


_OUTCOMES = {
    "YES": WhatsAppSendBatchItem.Outcome.STAY,
    "STAY": WhatsAppSendBatchItem.Outcome.STAY,
    "MANUAL": WhatsAppSendBatchItem.Outcome.MANUAL_ONLY,
    "LEAVE": WhatsAppSendBatchItem.Outcome.PROGRAM_OPT_OUT,
    "STOP": WhatsAppSendBatchItem.Outcome.STOP,
}


def record_reply(phone, keyword, program=None):
    """Update batch metrics from an inbound keyword reply."""
    outcome = _OUTCOMES.get((keyword or "").strip().upper())
    if outcome is None:
        return None
    qs = WhatsAppSendBatchItem.objects.filter(
        phone=normalize_phone(phone or ""),
        sent_at__isnull=False).select_related("batch")
    if program is not None:
        qs = qs.filter(batch__program=program)
    item = qs.order_by("-created_at").first()
    if item is None:
        return None
    item.outcome = outcome
    item.reply_keyword = keyword.strip().upper()
    item.replied_at = timezone.now()
    if item.status in (WhatsAppSendBatchItem.Status.SENT,
                       WhatsAppSendBatchItem.Status.DELIVERED,
                       WhatsAppSendBatchItem.Status.READ):
        item.status = WhatsAppSendBatchItem.Status.REPLIED
    item.save()
    recompute_metrics(item.batch)
    return item


def record_delivery_status(phone="", provider_message_id="",
                           status="", error=""):
    """Webhook delivery/read/failed status -> item + metrics.
    Invalid-number failures are counted separately."""
    qs = WhatsAppSendBatchItem.objects.select_related("batch")
    if provider_message_id:
        qs = qs.filter(provider_message_id=provider_message_id)
    elif phone:
        qs = qs.filter(phone=normalize_phone(phone),
                       sent_at__isnull=False)
    else:
        return None
    item = qs.order_by("-created_at").first()
    if item is None:
        return None
    status = (status or "").lower()
    now = timezone.now()
    if status == "delivered":
        item.delivered_at = item.delivered_at or now
        if item.status == WhatsAppSendBatchItem.Status.SENT:
            item.status = WhatsAppSendBatchItem.Status.DELIVERED
    elif status == "read":
        item.delivered_at = item.delivered_at or now
        item.read_at = item.read_at or now
        if item.status in (WhatsAppSendBatchItem.Status.SENT,
                           WhatsAppSendBatchItem.Status.DELIVERED):
            item.status = WhatsAppSendBatchItem.Status.READ
    elif status in ("failed", "undelivered"):
        invalid = any(token in (error or "").lower() for token in
                      ("invalid", "131026", "not a whatsapp", "unreachable"))
        item.status = (WhatsAppSendBatchItem.Status.INVALID if invalid
                       else WhatsAppSendBatchItem.Status.FAILED)
    else:
        return item
    item.save()
    recompute_metrics(item.batch)
    return item


def record_block_report(phone, program=None):
    """Block/report signal (when a provider surface exposes one)."""
    qs = WhatsAppSendBatchItem.objects.filter(
        phone=normalize_phone(phone or ""), sent_at__isnull=False) \
        .select_related("batch")
    if program is not None:
        qs = qs.filter(batch__program=program)
    item = qs.order_by("-created_at").first()
    if item is None:
        return None
    item.outcome = WhatsAppSendBatchItem.Outcome.BLOCK_REPORT
    item.save(update_fields=["outcome", "updated_at"])
    recompute_metrics(item.batch)
    return item


def _chunk_payload(chunk):
    return {
        "id": str(chunk.id), "number": chunk.number,
        "sent_at": chunk.sent_at.isoformat() if chunk.sent_at else None,
        "metrics": {
            "total": chunk.item_count, "sent": chunk.sent_count,
            "delivered": chunk.delivered_count,
            "read": chunk.read_count, "replies": chunk.reply_count,
            "stay": chunk.stay_count,
            "manual_only": chunk.manual_only_count,
            "program_opt_outs": chunk.program_opt_out_count,
            "stops": chunk.stop_count,
            "blocks_reports": chunk.block_report_count,
            "invalid_numbers": chunk.invalid_count,
        },
        "warning_active": chunk.warning_active,
        "warning_reasons": chunk.warning_reasons or [],
    }


def batch_payload(batch):
    chunks = [_chunk_payload(c)
              for c in batch.chunks.all().order_by("number")]
    warning_reasons = [r for c in chunks for r in c["warning_reasons"]] \
        or (batch.warning_reasons or [])
    unlock = observation_unlock_at(batch)
    locked = observation_locked(batch)
    last_chunk_sent_at = batch.last_chunk_sent_at or batch.trial_sent_at
    return {
        "id": str(batch.id), "program_id": str(batch.program_id),
        "program_slug": batch.program.slug, "kind": batch.kind,
        "status": batch.status, "batch_size": batch.batch_size,
        "opt_out_threshold_percent": batch.opt_out_threshold_percent,
        "observation_window_hours": batch.observation_window_hours,
        "block_report_threshold_count":
            batch.block_report_threshold_count,
        "opt_out_threshold_count": batch.opt_out_threshold_count,
        "invalid_threshold_count": batch.invalid_threshold_count,
        "metrics": {
            "total": batch.total_count, "queued": batch.queued_count,
            "sent": batch.sent_count, "delivered": batch.delivered_count,
            "read": batch.read_count, "replies": batch.reply_count,
            "stay": batch.stay_count,
            "manual_only": batch.manual_only_count,
            "program_opt_outs": batch.program_opt_out_count,
            "stops": batch.stop_count,
            "blocks_reports": batch.block_report_count,
            "invalid_numbers": batch.invalid_count,
            "negative_rate_percent": batch.negative_rate_percent,
        },
        # Who is actually in this group, so cleanup can be scoped
        # to the batch instead of the whole program list. No phone
        # numbers: name + welcome state is enough to pick.
        "items": [{
            "family_id": str(item.family_id),
            "family_name": item.family.name,
            "status": item.status,
            "outcome": item.outcome,
            "cleanup_marked": item.cleanup_marked,
        } for item in batch.items.select_related("family")
            .order_by("family__name")],
        "chunks": chunks,
        "latest_chunk_number": chunks[-1]["number"] if chunks else None,
        "warning_active": bool(batch.warning_active or warning_reasons),
        "warning_message": batch.warning_message,
        "warning_reasons": warning_reasons,
        "last_chunk_sent_at": last_chunk_sent_at.isoformat()
        if last_chunk_sent_at else None,
        "observation_unlock_at": unlock.isoformat() if unlock else None,
        "observation_locked": locked,
        "continue_locked": locked,
        "observation": {
            "window_hours": batch.observation_window_hours,
            "enabled": bool(batch.observation_window_hours),
            "last_chunk_sent_at": last_chunk_sent_at.isoformat()
            if last_chunk_sent_at else None,
            "unlock_at": unlock.isoformat() if unlock else None,
            "locked": locked,
            "override_by_phone": (batch.observation_override_by.phone
                                  if batch.observation_override_by_id
                                  else None),
            "override_at": batch.observation_override_at.isoformat()
            if batch.observation_override_at else None,
            "override_reason": batch.observation_override_reason,
        },
        "last_continued_by_phone": (batch.last_continued_by.phone
                                    if batch.last_continued_by_id else None),
        "last_continued_at": batch.last_continued_at.isoformat()
        if batch.last_continued_at else None,
        "warning_acknowledged_by_phone": (
            batch.warning_acknowledged_by.phone
            if batch.warning_acknowledged_by_id else None),
        "warning_acknowledged_at":
        batch.warning_acknowledged_at.isoformat()
        if batch.warning_acknowledged_at else None,
        "created_at": batch.created_at.isoformat(),
        "updated_at": batch.updated_at.isoformat(),
    }
