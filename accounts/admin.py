from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.action(description="Reset PIN (student forgot it)")
def reset_pin(modeladmin, request, queryset):
    queryset.update(pin="", pin_fails=0, pin_locked_until=None)


@admin.register(User)
class StudentAdmin(UserAdmin):
    list_display = ("username", "display_name", "goal_minutes", "streak", "xp", "is_staff")
    list_filter = ("is_staff", "is_active")
    search_fields = ("username", "display_name")
    ordering = ("username",)
    actions = [reset_pin]
    filter_horizontal = ("courses", "groups", "user_permissions")
    fieldsets = (
        (None, {"fields": ("username", "display_name", "password")}),
        ("Studies", {"fields": ("goal_minutes", "courses", "onboarded")}),
        ("Game", {"fields": ("xp", "coins", "sick_notes", "streak", "streak_date", "best_streak")}),
        ("Access", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
    )
