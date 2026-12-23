from django.contrib import admin
from django.urls import reverse

from .models import AuditLog, Contribution, Participation, Round, Tontine


class ReadOnlyMixin:
    """
    Consultation seule. Une modification ici contournerait les règles et le
    journal : un administrateur corrige depuis les pages de la tontine.
    """

    def has_add_permission(self, request, *args):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ParticipationInline(ReadOnlyMixin, admin.TabularInline):
    model = Participation
    extra = 0
    fields = ("user", "role", "status", "position", "joined_at")
    readonly_fields = ("joined_at",)


@admin.register(Tontine)
class TontineAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = (
        "name", "created_by", "contribution_amount", "currency",
        "frequency", "status", "start_date", "created_at",
    )
    list_filter = ("status", "frequency", "created_at")
    search_fields = ("name", "description", "created_by__username", "invite_code")
    readonly_fields = ("invite_code", "created_at", "updated_at")
    inlines = [ParticipationInline]

    def view_on_site(self, obj):
        return reverse("tontine_detail", args=[obj.pk])


@admin.register(Participation)
class ParticipationAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = ("user", "tontine", "role", "status", "position", "joined_at")
    list_filter = ("role", "status")
    search_fields = ("user__username", "tontine__name")
    readonly_fields = ("joined_at",)


@admin.register(Round)
class RoundAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = ("tontine", "number", "due_date", "beneficiary", "status", "closed_at")
    list_filter = ("status",)
    search_fields = ("tontine__name",)


@admin.register(Contribution)
class ContributionAdmin(ReadOnlyMixin, admin.ModelAdmin):
    list_display = (
        "participation", "round", "amount", "method", "paid_on",
        "status", "recorded_by", "reviewed_by",
    )
    list_filter = ("status", "method")
    search_fields = ("participation__user__username", "round__tontine__name", "reference")
    readonly_fields = ("recorded_at", "reviewed_at")

    def view_on_site(self, obj):
        return reverse("round_detail", args=[obj.round_id])


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyMixin, admin.ModelAdmin):
    """Le journal est en lecture seule, y compris pour les administrateurs."""

    list_display = ("created_at", "tontine", "actor", "action", "message")
    list_filter = ("action",)
    search_fields = ("tontine__name", "actor__username", "message")
