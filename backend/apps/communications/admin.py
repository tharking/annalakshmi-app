from django.contrib import admin

from .models import NotificationLog


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ["template", "phone", "status", "created_at"]
    list_filter = ["status", "template"]
    search_fields = ["phone", "template"]
    readonly_fields = ["id", "created_at", "updated_at"]
