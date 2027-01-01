"""Search for and request to join an existing family.

Flow: a signed-up user (who may already have a one-person family
record and service history from signing up alone) searches families
by name, sends a join request, and any existing adult member of
that family approves or declines -- in the app, or by tapping the
WhatsApp quick-reply buttons. Approval merges the requester's
family into the target family (merge_families), so history counts
together and the requester's number lives in exactly one family.
Decline/withdraw change nothing.

Privacy: search is signed-in only, matches family/adult-member
names only (a phone-like query matches nothing, so search can
never be used to look a number up), and results carry no phone,
email, home address, or minor names. The approver sees the
requester's name and how many people would join, never their
phone. Minors are never contacted and can never approve.
"""
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.core.permissions import get_user_family
from apps.core.utils import (
    display_name,
    is_fictional_phone,
    is_placeholder_family_name,
    is_placeholder_person_name,
    normalize_phone,
)

from .models import Family, FamilyJoinRequest, FamilyMember

MIN_QUERY_LENGTH = 3
SEARCH_LIMIT = 10
_PHONE_LIKE = re.compile(r"^\+?[\d\s().-]+$")


class JoinRequestError(Exception):
    """User-facing refusal (detail + machine code + HTTP status)."""

    def __init__(self, detail, code, status=400):
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status = status


def _adult_members(family):
    """Non-minor members. DOB decides when known; the explicit
    minor flag always wins (FamilyMember.is_minor)."""
    return [m for m in family.members.all() if not m.is_minor]


def approver_members(family):
    """Adult members who can approve/decline: reachable on WhatsApp
    (phone) -- in-app approval additionally needs their login."""
    return [m for m in _adult_members(family) if m.phone]


def _own_member(user, family):
    if family is None:
        return None
    member = getattr(user, "family_member", None)
    if member is not None and member.family_id == family.id:
        return member
    return family.members.filter(user=user).first()


def adult_bubbles(family):
    """Privacy-safe adult bubbles: first name + avatar only.

    No phone, no minor names, no address -- this is the most a
    same-last-name suggestion / search result / confirmation card
    for someone else's family may show (Dec 27 2026)."""
    bubbles = []
    for member in _adult_members(family):
        if is_placeholder_person_name(member.name):
            continue
        first = display_name(member.name, fallback="").split()
        if not first:
            continue
        avatar_url = None
        linked = getattr(member, "user", None)
        if linked is not None and getattr(linked, "profile_picture", None):
            from apps.core.utils import public_media_url

            avatar_url = public_media_url(linked.profile_picture.url)
        bubbles.append({"first_name": first[0],
                        "avatar_url": avatar_url})
    return bubbles[:6]


def privacy_family_payload(family):
    """Family name + adult bubbles; nothing else, ever."""
    bubbles = adult_bubbles(family)
    return {
        "id": str(family.id),
        "name": display_name(family.name),
        "adult_first_names": [b["first_name"] for b in bubbles[:4]],
        "adult_members": bubbles,
    }


def family_is_established(family, exclude_member_id=None):
    """True when the family has an adult identity beyond one person:
    another adult with a phone/login besides the excluded member, or
    2+ such adults overall. Established families are never merged by
    a volunteer action -- organizer only (Dec 27 2026)."""
    adults = [m for m in _adult_members(family) if m.phone or m.user_id]
    if exclude_member_id is not None:
        return any(m.pk != exclude_member_id for m in adults)
    return len(adults) >= 2


def expire_stale_join_requests(user=None, target_family=None):
    """Lazy 14-day expiry: pending past expires_at -> expired.

    Called on create/decide/list/state reads, so no cron is needed
    and an expired request can never be approved. Legacy rows with
    no expires_at get one from created_at + 14 days."""
    qs = FamilyJoinRequest.objects.filter(
        status=FamilyJoinRequest.Status.PENDING)
    if user is not None:
        qs = qs.filter(requester_user=user)
    if target_family is not None:
        qs = qs.filter(target_family=target_family)
    now = timezone.now()
    expired = 0
    for req in qs:
        deadline = req.expires_at or (
            req.created_at + timedelta(days=FamilyJoinRequest.EXPIRY_DAYS))
        if now >= deadline:
            req.status = FamilyJoinRequest.Status.EXPIRED
            req.expires_at = deadline
            req.decided_at = now
            req.save(update_fields=["status", "expires_at",
                                    "decided_at", "updated_at"])
            expired += 1
            _sync_onboarding_after_decision(req)
    return expired


def _sync_onboarding_after_decision(join_request):
    """Keep the requester's onboarding family step in step: approved
    completes it; declined/expired/withdrawn reopens it. Best-effort:
    onboarding state may not exist for pre-existing users."""
    from .models import OnboardingState

    state = OnboardingState.objects.filter(
        user=join_request.requester_user).first()
    if state is None:
        return
    now = timezone.now()
    if join_request.status == FamilyJoinRequest.Status.APPROVED:
        state.family_mode = OnboardingState.FamilyMode.JOINED_EXISTING
        state.family_completed_at = state.family_completed_at or now
        state.family_skipped_at = None
    elif state.family_mode == OnboardingState.FamilyMode.JOIN_PENDING:
        state.family_mode = OnboardingState.FamilyMode.NONE
    else:
        return
    state.save(update_fields=["family_mode", "family_completed_at",
                              "family_skipped_at", "updated_at"])


def requester_blocker(user):
    """Why this user cannot ask to join another family, or None.

    Joining merges the requester's whole family record, so it is
    only for a person on their own (no family yet, or the only
    adult with a number/login in their family -- children they
    registered move with them). A family with another adult is an
    established family: its adults did not ask to merge, so that
    path stays with the add-member merge confirm / an organizer.
    """
    family = get_user_family(user)
    if family is None:
        return None
    own = _own_member(user, family)
    if own is not None and own.is_minor:
        return JoinRequestError(
            "Children under 18 cannot ask to join a family. An adult "
            "in the family can add you from their family profile.",
            "minor_cannot_request", status=403)
    others = [m for m in _adult_members(family)
              if (own is None or m.pk != own.pk)
              and (m.phone or m.user_id)]
    if others:
        return JoinRequestError(
            "Your family already has another adult with a number, so "
            "it cannot be combined by one person asking. An adult in "
            "the other family can add your number from their family "
            "profile, or ask an organizer for help.",
            "established_family", status=409)
    return None


def _searchable_families(user):
    """Active, real-named families someone can actually approve for
    (at least one adult member with a phone)."""
    adult_with_phone = FamilyMember.objects.filter(
        family=OuterRef("pk")).exclude(phone="").filter(
        Q(is_minor_override__isnull=True)
        | Q(is_minor_override=False))
    qs = Family.objects.filter(is_active=True).annotate(
        _has_approver=Exists(adult_with_phone)).filter(
        _has_approver=True)
    own = get_user_family(user)
    # Test families (#245) are searchable only by a test account
    # (fictional login phone or own family flagged test); real
    # volunteers never find them. PR2 generalizes this with the
    # per-user debug toggle.
    if not (is_fictional_phone(getattr(user, "phone", ""))
            or (own is not None and own.is_demo)):
        qs = qs.filter(is_demo=False)
    if own is not None:
        qs = qs.exclude(pk=own.pk)
    return qs


def search_families(user, query):
    """Privacy-safe family search by family or adult member name.

    Returns dicts with id/name/adult first names only. A
    phone-like query returns nothing: numbers are never searchable
    and never shown.
    """
    query = str(query or "").strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise JoinRequestError(
            "Type at least 3 letters of the family name to search.",
            "query_too_short")
    digits = re.sub(r"\D", "", query)
    if _PHONE_LIKE.match(query) and len(digits) >= 7:
        return []
    adult_name_match = FamilyMember.objects.filter(
        family=OuterRef("pk"), name__icontains=query).filter(
        Q(is_minor_override__isnull=True)
        | Q(is_minor_override=False))
    families = (_searchable_families(user)
                .annotate(_member_match=Exists(adult_name_match))
                .filter(Q(name__icontains=query) | Q(_member_match=True))
                .prefetch_related("members")
                .order_by("name")[:SEARCH_LIMIT * 2])
    pending_target_ids = set(FamilyJoinRequest.objects.filter(
        requester_user=user, status=FamilyJoinRequest.Status.PENDING,
    ).values_list("target_family_id", flat=True))
    results = []
    for family in families:
        if is_placeholder_family_name(family.name):
            continue
        first_names = []
        for member in _adult_members(family):
            if is_placeholder_person_name(member.name):
                continue
            first = display_name(member.name, fallback="").split()
            if first and first[0] not in first_names:
                first_names.append(first[0])
        payload = privacy_family_payload(family)
        payload["adult_first_names"] = first_names[:4]
        payload["already_requested"] = family.id in pending_target_ids
        results.append(payload)
        if len(results) >= SEARCH_LIMIT:
            break
    return results


def _target_program(family):
    from apps.programs.models import ProgramMembership

    membership = family.program_memberships.filter(
        status=ProgramMembership.Status.ACTIVE).select_related(
        "program").order_by("created_at").first()
    return membership.program if membership else None


def _notify_approvers(join_request):
    """WhatsApp every adult member with a number (never a minor,
    never an opted-out number). Failure never blocks the request:
    the in-app card is always there."""
    from apps.communications.providers import (
        button_payload,
        first_name,
        send_whatsapp,
    )

    target = join_request.target_family
    program = _target_program(target)
    requester = display_name(join_request.requester_name,
                             fallback="A volunteer")
    for member in approver_members(target):
        try:
            send_whatsapp(
                member.phone,
                settings.WHATSAPP_FAMILY_JOIN_REQUEST_TEMPLATE,
                body=(f"Namaste {member.name}! {requester} signed up "
                      f"on Annalakshmi and asked to join "
                      f"{display_name(target.name)}. Tap Approve to "
                      "add them to your family (their past service "
                      "counts with yours), or Decline if this is not "
                      "your family member. You can also decide in "
                      "the app, under Family profile."),
                payload={
                    "template_params": [
                        first_name(member.name), requester],
                    "button_payloads": [
                        button_payload("family_join", action,
                                       join_request.id)
                        for action in ("approve", "decline")]},
                reference_type="family_join_request",
                reference_id=join_request.id, program=program,
                template_kind="family_join_request",
                dedupe_key=f"family_join_request:{join_request.id}:"
                           f"{member.id}")
        except Exception:
            pass


def _notify_requester_decision(join_request, approved):
    """Tell the requester the decision (family_join_decision,
    config-gated; inbox+push until Meta approves it). Declines
    are told too, plainly. Marked minors are never messaged."""
    from apps.communications.providers import first_name, send_whatsapp

    if getattr(join_request, "marked_minor", False):
        return
    user = join_request.requester_user
    target = join_request.target_family
    program = _target_program(target)
    family_name = display_name(target.name)
    if approved:
        decision = "approved your request to join their family."
        body = (f"Namaste {join_request.requester_name}! "
                f"{family_name} approved your request on the "
                "Annalakshmi app. You are now part of the family, "
                "and your past service counts with theirs. Sign in "
                "with this mobile number to see it.")
    else:
        decision = ("could not add you to their family at this "
                    "time.")
        body = (f"Namaste {join_request.requester_name}, "
                f"{family_name} could not add you to their family "
                "on the Annalakshmi app at this time. Your own "
                "family and service history are unchanged. Open "
                "the app if you need help.")
    try:
        send_whatsapp(
            user.phone or "", "", body=body,
            payload={"template_params": [
                first_name(join_request.requester_name),
                family_name, decision]},
            user=user, reference_type="family_join_request",
            reference_id=join_request.id, program=program,
            template_kind="family_join_decision",
            dedupe_key=f"family_join_decision:{join_request.id}:"
                       f"{'approved' if approved else 'declined'}")
    except Exception:
        pass


def _notify_approvers_status(join_request, body, status_key):
    """Family-join status change (withdrawn/expired) to the adult
    approvers, actor-excluded by construction (requester acted)."""
    from apps.communications.providers import (
        first_name,
        send_whatsapp,
        template_param_text,
    )

    target = join_request.target_family
    program = _target_program(target)
    for member in approver_members(target):
        try:
            send_whatsapp(
                member.phone or "", "", body=body,
                payload={"template_params": [
                    first_name(member.name),
                    template_param_text(body)]},
                user=member.user,
                reference_type="family_join_request",
                reference_id=join_request.id, program=program,
                template_kind="account_update",
                dedupe_key=f"family_join_{status_key}:"
                           f"{join_request.id}:{member.id}")
        except Exception:
            pass

def create_join_request(user, family_id, relationship="", message=""):
    expire_stale_join_requests(user=user)
    blocker = requester_blocker(user)
    if blocker is not None:
        raise blocker
    own_family = get_user_family(user)
    if own_family is not None and str(own_family.id) == str(family_id):
        raise JoinRequestError(
            "That is already your family.", "already_your_family",
            status=409)
    target = _searchable_families(user).filter(pk=family_id).first()
    if target is None or is_placeholder_family_name(target.name):
        raise JoinRequestError(
            "We could not find that family. Search again and pick "
            "from the list.", "family_not_found", status=404)
    pending = FamilyJoinRequest.objects.filter(
        requester_user=user,
        status=FamilyJoinRequest.Status.PENDING).first()
    if pending is not None:
        raise JoinRequestError(
            "You already asked "
            f"{display_name(pending.target_family.name)} to join. "
            "Withdraw that request before asking another family.",
            "request_already_pending", status=409)
    relationship = str(relationship or "").strip().lower()
    if relationship and relationship not in (
            FamilyMember.Relationship.values):
        raise JoinRequestError(
            "Please choose how you are related to this family: "
            "Spouse, Parent, Sibling, or Other.", "bad_relationship")
    if relationship == FamilyMember.Relationship.SELF:
        relationship = ""
    own_member = _own_member(user, own_family)
    requester_name = ""
    for candidate in (getattr(own_member, "name", ""), user.name):
        if candidate and not is_placeholder_person_name(candidate):
            requester_name = candidate.strip()[:120]
            break
    adults = children = 0
    if own_family is not None:
        for member in own_family.members.all():
            if member.is_minor:
                children += 1
            else:
                adults += 1
    join_request = FamilyJoinRequest.objects.create(
        requester_user=user, requester_family=own_family,
        adults_joining=max(adults, 1), children_joining=children,
        target_family=target, requester_name=requester_name,
        requester_family_name=(
            "" if own_family is None
            or is_placeholder_family_name(own_family.name)
            else own_family.name[:160]),
        relationship=relationship,
        expires_at=timezone.now() + timedelta(
            days=FamilyJoinRequest.EXPIRY_DAYS),
        message=str(message or "").strip()[:300])
    from .models import OnboardingState

    OnboardingState.objects.filter(user=user).update(
        family_mode=OnboardingState.FamilyMode.JOIN_PENDING,
        updated_at=timezone.now())
    _notify_approvers(join_request)
    return join_request


def _normalized_name(value):
    return " ".join(re.sub(r"[^a-z ]", " ", str(value or "").lower()).split())


def _name_no_number_match(target, name, exclude=None):
    """Adult member record in target with this exact name, no phone
    and no login -- the record to connect a new number to."""
    wanted = _normalized_name(name)
    if len(wanted.split()) < 2:
        return None
    for member in target.members.all():
        if exclude is not None and member.pk == exclude.pk:
            continue
        if member.is_minor or member.phone or member.user_id:
            continue
        if _normalized_name(member.name) == wanted:
            return member
    return None


def ensure_member_connected(user, target, name="", relationship=""):
    """User is a member of target with their number attached --
    one number, one family. Claims an unlinked same-number record,
    connects to a name-no-number record, else creates the record.
    Caller merges any previous (default) family first."""
    member = _own_member(user, target)
    if member is None and user.phone:
        member = target.members.filter(
            phone=normalize_phone(user.phone)).first()
        if member is not None and member.user_id in (None, user.id):
            member.user = user
            member.phone_verified = True
            member.save(update_fields=["user", "phone_verified",
                                       "updated_at"])
        else:
            member = None
    if member is None:
        # No record of theirs moved in: connect straight onto a
        # name-no-number record if one is waiting.
        match = _name_no_number_match(target, name or user.name)
        if match is not None:
            match.user = user
            match.phone = normalize_phone(user.phone or "")
            match.phone_verified = bool(user.phone)
            if relationship:
                match.relationship = relationship
            match.save(update_fields=[
                "user", "phone", "phone_verified", "relationship",
                "updated_at"])
            return match
        return FamilyMember.objects.create(
            family=target, user=user,
            name=name or user.name or display_name(target.name),
            relationship=relationship or FamilyMember.Relationship.OTHER,
            phone=user.phone or "", phone_verified=bool(user.phone))
    match = _name_no_number_match(target, name or user.name,
                                  exclude=member)
    if match is not None:
        from .merge import _merge_member_into

        member = _merge_member_into(match, member)
        if not member.phone and user.phone:
            member.phone = normalize_phone(user.phone)
            member.phone_verified = True
            member.save(update_fields=["phone", "phone_verified",
                                       "updated_at"])
        if member.user_id is None:
            member.user = user
            member.save(update_fields=["user", "updated_at"])
    changed = []
    if relationship and member.relationship != relationship:
        member.relationship = relationship
        changed.append("relationship")
    if user.phone and not member.phone and not FamilyMember.objects.filter(
            phone=normalize_phone(user.phone)).exclude(
            pk=member.pk).exists():
        member.phone = normalize_phone(user.phone)
        member.phone_verified = True
        changed += ["phone", "phone_verified"]
    if changed:
        member.save(update_fields=[*changed, "updated_at"])
    return member


def _ensure_requester_member(join_request, target):
    return ensure_member_connected(
        join_request.requester_user, target,
        name=join_request.requester_name,
        relationship=join_request.relationship)


def decide_join_request(join_request, approver_member, approve, via,
                        mark_minor=False):
    """Expiry is settled outside the decision transaction, so the
    expired mark survives the refusal it raises."""
    fresh = FamilyJoinRequest.objects.filter(pk=join_request.pk).first()
    if fresh is not None and fresh.status == \
            FamilyJoinRequest.Status.PENDING:
        deadline = fresh.expires_at or (
            fresh.created_at + timedelta(
                days=FamilyJoinRequest.EXPIRY_DAYS))
        if timezone.now() >= deadline:
            fresh.status = FamilyJoinRequest.Status.EXPIRED
            fresh.expires_at = deadline
            fresh.decided_at = timezone.now()
            fresh.save(update_fields=["status", "expires_at",
                                      "decided_at", "updated_at"])
            _sync_onboarding_after_decision(fresh)
            raise JoinRequestError(
                "This request expired after 14 days. They can ask "
                "again from the app.", "request_expired", status=410)
    return _decide_join_request(join_request, approver_member,
                                approve, via, mark_minor=mark_minor)


@transaction.atomic
def _decide_join_request(join_request, approver_member, approve, via,
                         mark_minor=False):
    """Approve (merge history into the target family) or decline.

    Returns (join_request, merge_counts_or_None). Raises
    JoinRequestError when the request is stale or the requester is
    no longer free to join; the request then stays pending for a
    human to decline/withdraw rather than merging on stale facts.
    """
    join_request = (FamilyJoinRequest.objects.select_for_update(of=("self",))
                    .select_related("target_family", "requester_user",
                                    "requester_family")
                    .get(pk=join_request.pk))
    if join_request.status != FamilyJoinRequest.Status.PENDING:
        raise JoinRequestError(
            "This request was already decided.", "already_decided",
            status=409)
    deadline = join_request.expires_at or (
        join_request.created_at + timedelta(
            days=FamilyJoinRequest.EXPIRY_DAYS))
    if timezone.now() >= deadline:
        join_request.status = FamilyJoinRequest.Status.EXPIRED
        join_request.expires_at = deadline
        join_request.decided_at = timezone.now()
        join_request.save(update_fields=[
            "status", "expires_at", "decided_at", "updated_at"])
        _sync_onboarding_after_decision(join_request)
        raise JoinRequestError(
            "This request expired after 14 days. They can ask again "
            "from the app.", "request_expired", status=410)
    target = join_request.target_family
    if approver_member is None or approver_member.family_id != target.id \
            or approver_member.is_minor:
        raise JoinRequestError(
            "Only an adult member of this family can decide.",
            "not_family_adult", status=403)
    if approver_member.user_id == join_request.requester_user_id:
        raise JoinRequestError(
            "You cannot approve your own request.", "self_approve",
            status=403)
    merge_counts = None
    if approve:
        requester = join_request.requester_user
        current_family = get_user_family(requester)
        if current_family is not None and current_family.id != target.id:
            blocker = requester_blocker(requester)
            if blocker is not None:
                raise blocker
            from .merge import merge_families

            merge_counts = merge_families(
                target, current_family, actor=requester)
        member = _ensure_requester_member(join_request, target)
        if mark_minor:
            # Approver says this person is under 18 (Kamal, Dec 27
            # 2026): minor record, phone cleared, never messaged
            # or shown publicly. Login stays but carries no
            # activity rights as a minor member.
            join_request.marked_minor = True
            member.is_minor_override = True
            member.phone = ""
            member.phone_verified = False
            if member.relationship in (
                    FamilyMember.Relationship.SELF,
                    FamilyMember.Relationship.OTHER):
                member.relationship = FamilyMember.Relationship.CHILD
            member.save(update_fields=[
                "is_minor_override", "phone", "phone_verified",
                "relationship", "updated_at"])
        join_request.status = FamilyJoinRequest.Status.APPROVED
    else:
        join_request.status = FamilyJoinRequest.Status.DECLINED
    join_request.decided_by_member = approver_member
    join_request.decided_via = via
    join_request.decided_at = timezone.now()
    join_request.save(update_fields=[
        "status", "decided_by_member", "decided_via", "decided_at",
        "marked_minor", "updated_at"])
    _sync_onboarding_after_decision(join_request)
    transaction.on_commit(
        lambda: _notify_requester_decision(join_request, approve))
    return join_request, merge_counts


def withdraw_join_request(join_request, user):
    if join_request.requester_user_id != user.id:
        raise JoinRequestError(
            "Only the person who asked can withdraw this request.",
            "not_requester", status=403)
    if join_request.status != FamilyJoinRequest.Status.PENDING:
        raise JoinRequestError(
            "This request was already decided.", "already_decided",
            status=409)
    join_request.status = FamilyJoinRequest.Status.WITHDRAWN
    join_request.decided_at = timezone.now()
    join_request.save(update_fields=["status", "decided_at",
                                     "updated_at"])
    _sync_onboarding_after_decision(join_request)
    requester = display_name(join_request.requester_name,
                             fallback="A volunteer")
    _notify_approvers_status(
        join_request,
        f"{requester} withdrew their request to join "
        f"{display_name(join_request.target_family.name)} on "
        "Annalakshmi. No action is needed.",
        "withdrawn")
    return join_request


def requester_payload(join_request):
    """What the requester sees: status + family name. No
    approver phone, ever."""
    target = join_request.target_family
    return {
        "id": str(join_request.id),
        "status": join_request.status,
        "family": {"id": str(target.id),
                   "name": display_name(target.name)},
        "relationship": join_request.relationship,
        "message": join_request.message,
        "created_at": join_request.created_at.isoformat(),
        "expires_at": (join_request.expires_at.isoformat()
                       if join_request.expires_at else None),
        "decided_at": (join_request.decided_at.isoformat()
                       if join_request.decided_at else None),
    }


def approver_payload(join_request):
    """What an adult member of the target family sees: who is
    asking and how many people would join. No phone, no minor
    names (children move with the requester, counted only)."""
    return {
        "id": str(join_request.id),
        "status": join_request.status,
        "requester_name": display_name(
            join_request.requester_name, fallback="A volunteer"),
        "requester_family_name": (
            display_name(join_request.requester_family_name, fallback="")
            if join_request.requester_family_name else ""),
        "adults_joining": join_request.adults_joining,
        "children_joining": join_request.children_joining,
        "relationship": join_request.relationship,
        "message": join_request.message,
        "created_at": join_request.created_at.isoformat(),
        "expires_at": (join_request.expires_at.isoformat()
                       if join_request.expires_at else None),
        "decided_at": (join_request.decided_at.isoformat()
                       if join_request.decided_at else None),
        "decided_via": join_request.decided_via,
        "marked_minor": join_request.marked_minor,
    }
