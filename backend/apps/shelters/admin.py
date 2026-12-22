from django.contrib import admin

from .models import CoordinatorAssignment, Shelter, ShelterVolunteer


@admin.register(Shelter)
class ShelterAdmin(admin.ModelAdmin):
    list_display = ["name", "program", "city", "area", "latitude",
                    "longitude", "meals_needed", "is_active"]
    list_filter = ["is_active", "program", "area"]
    search_fields = ["name", "city", "area"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(CoordinatorAssignment)
class CoordinatorAssignmentAdmin(admin.ModelAdmin):
    list_display = ["user", "shelter", "role", "is_active"]
    list_filter = ["role", "is_active"]


@admin.register(ShelterVolunteer)
class ShelterVolunteerAdmin(admin.ModelAdmin):
    list_display = ["family", "shelter", "eligible", "preferred",
                    "is_active", "source"]
    list_filter = ["eligible", "preferred", "is_active", "source"]
