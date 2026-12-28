from django.contrib import admin

from .models import (
    AppNotification,
    NotificationLog,
    PushDevice,
    PushTicket,
    WhatsAppOptIn,
    WhatsAppOptInEvent,
    WhatsAppPhoneSuppression,
    WhatsAppSendBatch,
    WhatsAppSendBatchChunk,
    WhatsAppSendBatchEvent,
    WhatsAppSendBatchItem,
)


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ["template", "program", "phone", "status", "created_at"]
    list_filter = ["status", "template", "program"]
    search_fields = ["phone", "template"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppOptIn)
class WhatsAppOptInAdmin(admin.ModelAdmin):
    list_display = ["family", "program", "status", "source",
                    "recorded_by", "recorded_at", "intro_sent_at"]
    list_filter = ["status", "program"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppOptInEvent)
class WhatsAppOptInEventAdmin(admin.ModelAdmin):
    list_display = ["opt_in", "from_status", "to_status", "source",
                    "recorded_by", "created_at"]
    readonly_fields = ["id", "opt_in", "from_status", "to_status",
                       "basis", "source", "recorded_by", "created_at",
                       "updated_at"]


@admin.register(WhatsAppPhoneSuppression)
class WhatsAppPhoneSuppressionAdmin(admin.ModelAdmin):
    list_display = ["phone", "program", "reason", "created_at"]
    search_fields = ["phone"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppSendBatch)
class WhatsAppSendBatchAdmin(admin.ModelAdmin):
    list_display = ["program", "kind", "status", "sent_count",
                    "queued_count", "warning_active", "created_at"]
    list_filter = ["status", "program"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppSendBatchChunk)
class WhatsAppSendBatchChunkAdmin(admin.ModelAdmin):
    list_display = ["batch", "number", "sent_at", "sent_count",
                    "warning_active"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppSendBatchItem)
class WhatsAppSendBatchItemAdmin(admin.ModelAdmin):
    list_display = ["family", "phone", "status", "outcome", "batch", "chunk"]
    list_filter = ["status", "outcome"]
    search_fields = ["phone", "family__name"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(WhatsAppSendBatchEvent)
class WhatsAppSendBatchEventAdmin(admin.ModelAdmin):
    list_display = ["batch", "action", "actor", "created_at"]
    readonly_fields = ["id", "batch", "action", "actor", "detail",
                       "created_at", "updated_at"]


@admin.register(AppNotification)
class AppNotificationAdmin(admin.ModelAdmin):
    list_display = ["kind", "program", "recipient_phone", "read_at",
                    "action_taken", "push_status", "created_at"]
    list_filter = ["kind", "program", "push_status"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(PushDevice)
class PushDeviceAdmin(admin.ModelAdmin):
    list_display = ["user", "platform", "enabled", "last_seen_at"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(PushTicket)
class PushTicketAdmin(admin.ModelAdmin):
    list_display = ["ticket_id", "status", "error_code",
                    "receipt_checked_at", "created_at"]
    list_filter = ["status", "error_code"]
    readonly_fields = ["id", "created_at", "updated_at"]
