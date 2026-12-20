from django.contrib import admin

from .models import CoordinatorAssignment, Shelter


@admin.register(Shelter)
class ShelterAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "area", "meals_needed", "is_active"]
    list_filter = ["is_active", "area"]
    search_fields = ["name", "city", "area"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(CoordinatorAssignment)
class CoordinatorAssignmentAdmin(admin.ModelAdmin):
    list_display = ["user", "shelter", "role", "is_active"]
    list_filter = ["role", "is_active"]
