from django.contrib import admin

from .models import ClientError, RequestStat, TelemetryEvent


@admin.register(ClientError)
class ClientErrorAdmin(admin.ModelAdmin):
    list_display = ["error_type", "screen", "build_number",
                    "ota_update_id", "platform", "created_at"]
    list_filter = ["error_type", "platform", "build_number"]
    readonly_fields = [f.name for f in ClientError._meta.fields]


@admin.register(TelemetryEvent)
class TelemetryEventAdmin(admin.ModelAdmin):
    list_display = ["event", "screen", "app_version", "build_number",
                    "platform", "created_at"]
    list_filter = ["event", "platform", "app_version"]
    readonly_fields = [f.name for f in TelemetryEvent._meta.fields]


@admin.register(RequestStat)
class RequestStatAdmin(admin.ModelAdmin):
    list_display = ["bucket_start", "route", "method", "status", "count"]
    list_filter = ["status", "method"]
    readonly_fields = [f.name for f in RequestStat._meta.fields]
