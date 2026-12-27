from django.contrib import admin

from .models import Pact, PactMember, Room


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "owner", "created")
    search_fields = ("name", "code")
    raw_id_fields = ("owner", "members")


class PlayerInline(admin.TabularInline):
    model = PactMember
    raw_id_fields = ("user",)
    extra = 0


@admin.register(Pact)
class PactAdmin(admin.ModelAdmin):
    list_display = ("room", "stake", "min_minutes", "start", "end", "state")
    raw_id_fields = ("creator",)
    inlines = [PlayerInline]
