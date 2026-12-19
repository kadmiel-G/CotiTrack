"""Administration des abonnements.

Prix, limites, textes des formules, prestataire et période de grâce se
modifient ici ; chaque modification est écrite dans le journal
d'administration. Paiements, justificatifs et historiques sont en lecture
seule : personne ne peut marquer un paiement comme réussi à la main.
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from . import services
from .models import (
    BillingAuditLog,
    BillingSettings,
    Invoice,
    Payment,
    PaymentProvider,
    Subscription,
    SubscriptionHistory,
    SubscriptionPlan,
)


class AuditedAdmin(admin.ModelAdmin):
    """Écrit chaque création ou modification dans le journal d'administration."""

    audit_action = "CHANGED"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        changed = ", ".join(form.changed_data) or "aucun champ"
        verb = "modifié" if change else "créé"
        services.admin_log(request.user, f"{obj._meta.model_name.upper()}_{'UPDATED' if change else 'CREATED'}",
                           obj, f"{obj._meta.verbose_name.capitalize()} « {obj} » {verb} : {changed}.")

    def has_delete_permission(self, request, obj=None):
        return False


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(AuditedAdmin):
    list_display = ("name", "code", "price_monthly", "currency", "max_members_per_tontine",
                    "max_active_tontines", "is_public", "sort_order")
    list_editable = ()
    fieldsets = (
        (None, {"fields": ("code", "name", "tagline", "is_public", "sort_order")}),
        ("Prix et limites", {"fields": ("price_monthly", "currency", "max_members_per_tontine",
                                         "max_active_tontines")}),
        ("Contenu affiché", {"fields": ("features", "upcoming_features")}),
        ("Préparé pour plus tard (non actif)", {"classes": ("collapse",),
                                                "fields": ("annual_discount_percent", "trial_days")}),
    )

    def get_readonly_fields(self, request, obj=None):
        return ("code",) if obj else ()


@admin.register(PaymentProvider)
class PaymentProviderAdmin(AuditedAdmin):
    list_display = ("name", "code", "is_enabled", "environment", "methods", "countries")


@admin.register(BillingSettings)
class BillingSettingsAdmin(AuditedAdmin):
    list_display = ("__str__", "grace_days", "period_days")

    def has_add_permission(self, request):
        return not BillingSettings.objects.exists()


@admin.register(Subscription)
class SubscriptionAdmin(ReadOnlyAdmin):
    list_display = ("user", "plan", "status", "current_period_end", "scheduled_plan", "updated_at")
    list_filter = ("status", "plan")
    search_fields = ("user__username", "user__email")

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "title": "Abonnements (suspension depuis le tableau de bord)"}
        return super().changelist_view(request, extra_context)


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("reference", "user", "plan", "kind", "amount", "currency", "status",
                    "provider_status", "created_at", "confirmed_at", "applied_at")
    list_filter = ("status", "kind", "provider", "plan")
    search_fields = ("reference", "provider_transaction_id", "user__username")
    date_hierarchy = "created_at"


@admin.register(Invoice)
class InvoiceAdmin(ReadOnlyAdmin):
    list_display = ("number", "user", "plan_name", "amount", "currency", "issued_at", "voir")
    search_fields = ("number", "user__username")

    @admin.display(description="Justificatif")
    def voir(self, obj):
        return format_html('<a href="{}">Ouvrir</a>', reverse("invoice", args=[obj.number]))


@admin.register(SubscriptionHistory)
class SubscriptionHistoryAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "subscription", "action", "from_plan", "to_plan", "actor", "note")
    list_filter = ("action",)


@admin.register(BillingAuditLog)
class BillingAuditLogAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "actor", "action", "target", "message")
    list_filter = ("action",)
    search_fields = ("target", "message", "actor__username")
