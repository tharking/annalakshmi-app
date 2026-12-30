"""Optional inbox notices for newly opened Signups at mapped shelters."""

from collections import defaultdict

from django.utils import timezone

from apps.communications.app_notifications import signup_deep_link
from apps.communications.models import AppNotification
from apps.families.models import FamilyMember
from apps.programs.access import user_blocked
from apps.programs.models import ProgramMembership

from .models import Shift


def notify_open_signups(created):
    """Only opted-in adult logins. No contact data, push, or WhatsApp sends."""
    by_shelter = defaultdict(list)
    today = timezone.localdate()
    for shift in created:
        if (shift.date >= today and shift.status == Shift.Status.OPEN
                and not shift.primary_shift_id and shift.shelter.is_active):
            by_shelter[shift.shelter_id].append(shift)
    for shelter_id, shifts in by_shelter.items():
        shelter = shifts[0].shelter
        program = shelter.program
        if not program.is_active:
            continue
        members = FamilyMember.objects.filter(
            user__is_active=True,
            user__app_notification_preference__signup_alerts=True,
            family__is_active=True,
            family__program_memberships__program=program,
            family__program_memberships__status=ProgramMembership.Status.ACTIVE,
            family__shelter_mappings__shelter_id=shelter_id,
            family__shelter_mappings__is_active=True,
            family__shelter_mappings__eligible=True,
        ).select_related("user", "family").distinct()
        notices = []
        for member in members:
            if (member.is_minor or member.relationship == "child"
                    or user_blocked(program, member.user, member.family)):
                continue
            for shift in shifts:
                notices.append(AppNotification(
                    recipient_user=member.user, recipient_phone="", program=program,
                    kind="open_signup", title="New Signup at " + shelter.name[:140],
                    body=f"See available roles for {shift.date:%b %d, %Y}.",
                    reference_type="shift", reference_id=str(shift.pk),
                    deep_link=signup_deep_link(shift.pk),
                    dedupe_key=f"open_signup:{member.user_id}:{shift.pk}"))
        AppNotification.objects.bulk_create(notices, ignore_conflicts=True, batch_size=250)
