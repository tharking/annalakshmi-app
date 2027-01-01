"""Branded coordinator/admin web pages (server-rendered, staff only)."""
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.families.models import Family
from apps.recognition.services import award_rankings
from apps.shelters.models import Shelter
from apps.shifts.models import ServiceRecord, Shift, ShiftOffer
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


def about(request):
    return render(request, "core/about.html")


def app_config(request):
    """Public release/compatibility config (no user data): track,
    beta invite-only, min/latest app version, feature flags.
    The app checks this on launch; see docs/release-tracks.md."""
    from .release import app_config_payload

    return JsonResponse(app_config_payload())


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
    whatsapp = {
        "source": config.source,
        "configured": bool(config.access_token
                           and config.phone_number_id),
        "phone_number_id_set": bool(config.phone_number_id),
        "template_language": config.template_language,
        "api_version": config.api_version,
    }
    # Staging-only deep diagnostics (?debug=whatsapp): ID suffixes,
    # latest send errors (masked phone, no body/code), and Meta
    # debug_token app/scopes. Never token/secret values. Needed
    # Dec 22: Meta 190 and staff log unreachable while OTP fails.
    if (request.GET.get("debug") == "whatsapp"
            and settings.APP_ENVIRONMENT == "staging"
            and _is_staff_request(request)):
        whatsapp.update(_whatsapp_debug(config))
    return JsonResponse({"status": "ok", "database": "ok",
                         "whatsapp": whatsapp})


def _is_staff_request(request):
    """Deep diagnostics need a staff session or staff API token."""
    if getattr(request, "user", None) is not None and request.user.is_authenticated:
        return bool(request.user.is_staff)
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Token "):
        from rest_framework.authtoken.models import Token
        return Token.objects.filter(key=auth[6:].strip(), user__is_staff=True).exists()
    return False


def _suffix(value):
    value = str(value or "")
    return value[-4:] if value else ""


def _whatsapp_debug(config):
    import json
    import urllib.parse
    import urllib.request

    from apps.communications.models import NotificationLog

    logs = []
    for log in NotificationLog.objects.order_by("-created_at")[:5]:
        digits = "".join(c for c in log.phone if c.isdigit())
        logs.append({
            "created_at": log.created_at.isoformat(),
            "phone_masked": ("***" + digits[-4:]) if digits else "",
            "template": log.template, "status": log.status,
            "error": log.error[:1000],
        })
    debug = {
        "phone_number_id_suffix": _suffix(config.phone_number_id),
        "waba_id_suffix": _suffix(settings.WHATSAPP_BUSINESS_ACCOUNT_ID),
        "meta_app_id_suffix": _suffix(settings.META_APP_ID),
        "token_length": len(config.access_token or ""),
        "logs": logs,
    }
    # whatsapp_business_management API test calls (app review needs
    # at least one recognised management call): read the WABA and
    # list its message templates with the system-user token. Read
    # only, Bearer header (token never in URL/logs/response).
    if config.access_token and settings.WHATSAPP_BUSINESS_ACCOUNT_ID:
        debug["management_api"] = _whatsapp_management_reads(config)
    app_secret = settings.META_APP_SECRET or settings.WHATSAPP_APP_SECRET
    if config.access_token and settings.META_APP_ID and app_secret:
        query = urllib.parse.urlencode({
            "input_token": config.access_token,
            "access_token": f"{settings.META_APP_ID}|{app_secret}",
        })
        url = (f"https://graph.facebook.com/{config.api_version}"
               f"/debug_token?{query}")
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                data = json.loads(resp.read().decode()).get("data", {})
            debug["debug_token"] = {
                "app_id_suffix": _suffix(data.get("app_id")),
                "type": data.get("type"),
                "is_valid": data.get("is_valid"),
                "expires_at": data.get("expires_at"),
                "scopes": data.get("scopes"),
                "granular_scopes": [
                    {"scope": g.get("scope"),
                     "target_suffixes": [_suffix(t) for t in
                                         g.get("target_ids", [])]}
                    for g in data.get("granular_scopes", [])],
                "error": data.get("error"),
            }
        except Exception as exc:
            detail = ""
            if hasattr(exc, "read"):
                try:
                    detail = exc.read().decode()[:1000]
                except Exception:
                    detail = ""
            debug["debug_token_error"] = f"{exc} {detail}".strip()[:1000]
    return debug


def _meta_error(exc):
    """Sanitised Meta error: code/message/type only, IDs masked."""
    import json

    detail = ""
    if hasattr(exc, "read"):
        try:
            detail = exc.read().decode()
        except Exception:
            detail = ""
    try:
        error = json.loads(detail).get("error", {})
    except Exception:
        error = {}
    message = str(error.get("message") or exc)
    for value in (settings.WHATSAPP_BUSINESS_ACCOUNT_ID,
                  settings.WHATSAPP_PHONE_NUMBER_ID):
        if value:
            message = message.replace(str(value), "***" + _suffix(value))
    return {"code": error.get("code"),
            "subcode": error.get("error_subcode"),
            "type": error.get("type"),
            "message": message[:500]}


def _whatsapp_management_reads(config):
    """WABA read + template list (whatsapp_business_management)."""
    import json
    import urllib.parse
    import urllib.request

    waba = settings.WHATSAPP_BUSINESS_ACCOUNT_ID
    base = f"https://graph.facebook.com/{config.api_version}/{waba}"

    def get(path, params):
        url = f"{base}{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {config.access_token}"})
        with urllib.request.urlopen(request, timeout=15) as resp:
            return json.loads(resp.read().decode())

    result = {}
    try:
        data = get("", {"fields": "id,name"})
        result["waba_read"] = {
            "ok": True, "id_suffix": _suffix(data.get("id")),
            "name": data.get("name")}
    except Exception as exc:
        result["waba_read"] = {"ok": False, "error": _meta_error(exc)}
    try:
        data = get("/message_templates", {
            "fields": "name,status,category,language", "limit": 50})
        templates = [{
            "name": t.get("name"), "status": t.get("status"),
            "category": t.get("category"), "language": t.get("language"),
        } for t in data.get("data", [])]
        result["template_list"] = {
            "ok": True, "count": len(templates), "templates": templates}
    except Exception as exc:
        result["template_list"] = {"ok": False, "error": _meta_error(exc)}
    return result
