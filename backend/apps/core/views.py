"""Branded coordinator/admin web pages (server-rendered, staff only)."""
from django.contrib.admin.views.decorators import staff_member_required
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.families.models import Family
from apps.recognition.services import award_rankings
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer, WaitlistEntry
from apps.shifts.services import rank_families


@staff_member_required
def dashboard(request):
    today = timezone.localdate()
    upcoming = (Shift.objects.filter(date__gte=today, primary_shift__isnull=True)
                .select_related("shelter").order_by("date")[:10])
    context = {
        "shelter_count": Shelter.objects.filter(is_active=True).count(),
        "family_count": Family.objects.filter(is_active=True).count(),
        "open_shifts": Shift.objects.filter(status=Shift.Status.OPEN, date__gte=today, primary_shift__isnull=True).count(),
        "pending_offers": ShiftOffer.objects.filter(status=ShiftOffer.Status.OFFERED).count(),
        "waitlist_count": WaitlistEntry.objects.filter(
            status=WaitlistEntry.Status.WAITING).count(),
        "services_12m": ServiceRecord.objects.filter(
            verified=True, service_date__gte=today.replace(year=today.year - 1)).count()
        if today.month != 2 or today.day != 29 else 0,
        "upcoming": upcoming,
        "awards": award_rankings()[:5],
    }
    return render(request, "core/dashboard.html", context)


@staff_member_required
def shelter_list(request):
    shelters = Shelter.objects.all().order_by("name")
    return render(request, "core/shelters.html", {"shelters": shelters})


@staff_member_required
def shelter_add(request):
    error = None
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        if not name:
            error = "Name is required."
        elif Shelter.objects.filter(name__iexact=name).exists():
            error = "A shelter with that name already exists."
        else:
            Shelter.objects.create(
                name=name, address=request.POST.get("address", ""),
                city=request.POST.get("city", ""), area=request.POST.get("area", ""),
                meals_needed=int(request.POST.get("meals_needed") or 50),
                contact_name=request.POST.get("contact_name", ""),
                notes=request.POST.get("notes", ""))
            return redirect("web-shelters")
    return render(request, "core/shelter_add.html", {"error": error})


@staff_member_required
def roster(request):
    """Upcoming roster + fair-scheduling ranking (why each family ranks there)."""
    today = timezone.localdate()
    shifts = (Shift.objects.filter(date__gte=today, primary_shift__isnull=True).select_related("shelter")
              .prefetch_related("offers__family").order_by("date")[:30])
    return render(request, "core/roster.html",
                  {"shifts": shifts, "ranking": rank_families()[:15]})


@staff_member_required
def family_list(request):
    families = (Family.objects.filter(is_active=True)
                .prefetch_related("members", "service_records").order_by("name"))
    return render(request, "core/families.html", {"families": families})


def privacy_policy(request):
    return render(request, "core/privacy.html")


def terms_of_use(request):
    return render(request, "core/terms.html")


def healthz(request):
    """Unauthenticated liveness/readiness probe for Railway healthchecks.

    Returns 200 only when the database answers AND migrations are
    fully applied; no user data, no auth. A bare SELECT 1 once let
    Railway mark an unmigrated deploy healthy while every DB-backed
    API returned 500. Exempt from the HTTPS redirect
    (SECURE_REDIRECT_EXEMPT) because platform healthchecks arrive
    over plain HTTP inside the network.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            return JsonResponse(
                {"status": "error", "database": "migrations_pending"},
                status=503)
    except Exception:
        return JsonResponse({"status": "error", "database": "unavailable"},
                            status=503)
    # WhatsApp config booleans only (never secrets): lets operators
    # tell "provider not configured" from a Meta-side send error
    # without shell access. Dec 22, 2026 OTPs silently failed.
    from apps.communications.resolution import resolve_whatsapp

    config = resolve_whatsapp(None)
    return JsonResponse({
        "status": "ok", "database": "ok",
        "whatsapp": {
            "source": config.source,
            "configured": bool(config.access_token
                               and config.phone_number_id),
            "phone_number_id_set": bool(config.phone_number_id),
            "template_language": config.template_language,
            "api_version": config.api_version,
        },
    })
