from django.contrib import admin

from .models import ImportBatch, ImportRecord


class RecordInline(admin.TabularInline):
    model = ImportRecord
    extra = 0
    readonly_fields = ["row_number", "service_date", "shelter_name", "family_name",
                       "status", "message"]


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = ["filename", "program", "status", "total_rows", "matched_rows",
                    "duplicate_rows", "conflict_rows", "imported_rows", "created_at"]
    list_filter = ["status"]
    inlines = [RecordInline]
