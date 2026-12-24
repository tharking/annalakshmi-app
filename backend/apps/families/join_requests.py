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
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.core.permissions import get_user_family
from apps.core.utils import (
    display_name,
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
        | Q(is_minor_override=False)).filter(
        Q(date_of_birth__isnull=True)
        | Q(date_of_birth__lte=date.today() - timedelta(days=365 * 18)))
    qs = Family.objects.filter(is_active=True, is_demo=False).annotate(
        _has_approver=Exists(adult_with_phone)).filter(
        _has_approver=True)
    own = get_user_family(user)
    if own is not None:
        qs = qs.exclude(pk=own.pk)
    return qs


def search_families(user, query):
    """Privacy-safe family search by family or adult member name.

    Returns dicts with id/name/city/adult first names only. A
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
        | Q(is_minor_override=False)).filter(
        Q(date_of_birth__isnull=True)
        | Q(date_of_birth__lte=date.today() - timedelta(days=365 * 18)))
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
        results.append({
            "id": str(family.id),
            "name": display_name(family.name),
            "city": family.city or "",
            "adult_first_names": first_names[:4],
            "already_requested": family.id in pending_target_ids,
        })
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
    from apps.communications.optin import is_suppressed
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
        if is_suppressed(member.phone, program):
            continue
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
                        first_name(member.name), requester,
                        display_name(target.name)],
                    "button_payloads": [
                        button_payload("family_join", action,
                                       join_request.id)
                        for action in ("approve", "decline")]},
                reference_type="family_join_request",
                reference_id=join_request.id, program=program,
                template_kind="family_join_request")
        except Exception:
            pass


def _notify_requester_approved(join_request):
    """Tell the requester they are in, reusing the approved
    family_invite template ("added you to their family"). A decline
    sends nothing: the app shows it, quietly."""
    from apps.communications.optin import is_suppressed
    from apps.communications.providers import (
        button_payload,
        first_name,
        send_whatsapp,
    )

    user = join_request.requester_user
    target = join_request.target_family
    program = _target_program(target)
    if not user.phone or is_suppressed(user.phone, program):
        return
    member = _own_member(user, target)
    try:
        send_whatsapp(
            user.phone, settings.WHATSAPP_FAMILY_INVITE_TEMPLATE,
            body=(f"Namaste {join_request.requester_name}! "
                  f"{display_name(target.name)} approved your request "
                  "on the Annalakshmi app. You are now part of the "
                  "family, and your past service counts with theirs. "
                  "Sign in with this mobile number to see it."),
            payload={
                "template_params": [
                    first_name(join_request.requester_name),
                    first_name(target.name)],
                "button_payloads": [
                    button_payload("family_invite", action,
                                   member.id if member else target.id)
                    for action in ("confirm", "stop")]},
            reference_type="family_join_request",
            reference_id=join_request.id, program=program,
            template_kind="family_invite")
    except Exception:
        pass


def create_join_request(user, family_id, relationship="", message=""):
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
        message=str(message or "").strip()[:300])
    _notify_approvers(join_request)
    return join_request


def _ensure_requester_member(join_request, target):
    """After any merge, the requester is a member of the target
    family with their number attached -- one number, one family."""
    user = join_request.requester_user
    member = _own_member(user, target)
    if member is None and user.phone:
        # The family may already carry this number on an unlinked
        # record (added before the person signed up): claim that
        # record instead of creating a second one for the number.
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
        member = FamilyMember.objects.create(
            family=target, user=user,
            name=join_request.requester_name or user.name
            or display_name(target.name),
            relationship=join_request.relationship
            or FamilyMember.Relationship.OTHER,
            phone=user.phone or "", phone_verified=bool(user.phone))
        return member
    changed = []
    if join_request.relationship and \
            member.relationship != join_request.relationship:
        member.relationship = join_request.relationship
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


@transaction.atomic
def decide_join_request(join_request, approver_member, approve, via):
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
        _ensure_requester_member(join_request, target)
        join_request.status = FamilyJoinRequest.Status.APPROVED
    else:
        join_request.status = FamilyJoinRequest.Status.DECLINED
    join_request.decided_by_member = approver_member
    join_request.decided_via = via
    join_request.decided_at = timezone.now()
    join_request.save(update_fields=[
        "status", "decided_by_member", "decided_via", "decided_at",
        "updated_at"])
    if approve:
        transaction.on_commit(
            lambda: _notify_requester_approved(join_request))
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
    return join_request


def requester_payload(join_request):
    """What the requester sees: status + family name/city. No
    approver phone, ever."""
    target = join_request.target_family
    return {
        "id": str(join_request.id),
        "status": join_request.status,
        "family": {"id": str(target.id),
                   "name": display_name(target.name),
                   "city": target.city or ""},
        "relationship": join_request.relationship,
        "message": join_request.message,
        "created_at": join_request.created_at.isoformat(),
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
        "decided_at": (join_request.decided_at.isoformat()
                       if join_request.decided_at else None),
        "decided_via": join_request.decided_via,
    }
