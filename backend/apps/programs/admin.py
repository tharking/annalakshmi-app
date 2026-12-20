from django.contrib import admin

from .models import (
    ChannelConfigAuditLog,
    DuplicatePhoneReview,
    MetaConnectSession,
    Program,
    ProgramChannelConfig,
    ProgramMembership,
    ProgramSupervisor,
)


class MembershipInline(admin.TabularInline):
    model = ProgramMembership
    extra = 0
    fields = ["family", "role", "status", "joined_via"]


class SupervisorInline(admin.TabularInline):
    model = ProgramSupervisor
    extra = 0
    fields = ["user", "is_active"]


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "city", "region", "is_active", "is_default"]
    list_filter = ["is_active", "is_default"]
    search_fields = ["name", "slug", "city"]
    prepopulated_fields = {"slug": ["name"]}
    inlines = [SupervisorInline, MembershipInline]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(ProgramChannelConfig)
class ProgramChannelConfigAdmin(admin.ModelAdmin):
    """Channel config in admin: secret ciphertext is never shown."""

    list_display = ["program", "whatsapp_enabled", "facebook_enabled",
                    "instagram_enabled", "posting_mode", "last_updated_by",
                    "updated_at"]
    readonly_fields = ["id", "created_at", "updated_at",
                       "whatsapp_access_token_enc", "whatsapp_app_secret_enc",
                       "whatsapp_webhook_verify_token_enc",
                       "facebook_page_access_token_enc",
                       "instagram_access_token_enc"]

    def get_readonly_fields(self, request, obj=None):
        # Hide ciphertext values entirely; supervisors edit secrets
        # write-only in the app.
        return [f for f in self.readonly_fields if not f.endswith("_enc")]

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return [f for f in fields if not f.endswith("_enc")]


@admin.register(ProgramMembership)
class ProgramMembershipAdmin(admin.ModelAdmin):
    list_display = ["family", "program", "status", "joined_via", "created_at"]
    list_filter = ["status", "program"]


@admin.register(ProgramSupervisor)
class ProgramSupervisorAdmin(admin.ModelAdmin):
    list_display = ["user", "program", "is_active", "created_at"]
    list_filter = ["is_active", "program"]


@admin.register(ChannelConfigAuditLog)
class ChannelConfigAuditLogAdmin(admin.ModelAdmin):
    list_display = ["program", "changed_by", "changed_fields", "created_at"]
    readonly_fields = ["id", "program", "changed_by", "changed_fields",
                       "created_at", "updated_at"]


@admin.register(MetaConnectSession)
class MetaConnectSessionAdmin(admin.ModelAdmin):
    """Connect attempts: encrypted assets and the state nonce are
    never shown, even to staff."""

    list_display = ["program", "user", "channel", "status", "error_code",
                    "expires_at", "completed_at", "created_at"]
    list_filter = ["channel", "status"]
    readonly_fields = ["id", "program", "user", "channel", "status",
                       "error_code", "expires_at", "completed_at",
                       "created_at", "updated_at"]

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return [f for f in fields if f not in ("assets_enc", "state_nonce")]


@admin.register(DuplicatePhoneReview)
class DuplicatePhoneReviewAdmin(admin.ModelAdmin):
    list_display = ["phone", "program", "reason", "status",
                    "incoming_name", "existing_family", "created_at"]
    list_filter = ["status", "reason", "program"]
    search_fields = ["phone", "incoming_name"]
    readonly_fields = ["id", "created_at", "updated_at"]
