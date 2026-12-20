from django.contrib import admin

from .models import RecognitionPost


@admin.register(RecognitionPost)
class RecognitionPostAdmin(admin.ModelAdmin):
    list_display = ["title", "program", "shelter", "award_tier", "status", "published_at"]
    list_filter = ["status", "award_tier", "program", "shelter"]
    search_fields = ["title", "body"]
