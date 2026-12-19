"""
Abonnements CotiTrack.

Les abonnements sont totalement séparés des cotisations des tontines :
CotiTrack encaisse seulement le prix de sa formule, jamais l'argent des
membres. Un abonnement n'est activé qu'après confirmation du paiement par
le prestataire (voir le module de paiement de l'API NestJS).

Django est propriétaire de ces tables ; Prisma les relit (db pull).
"""

import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class SubscriptionPlan(models.Model):
    """Formule commerciale. Prix, limites et textes se règlent dans l'admin."""

    code = models.SlugField("code", max_length=30, unique=True,
                            help_text="Identifiant technique stable (FREE, STANDARD…). Ne pas changer.")
    name = models.CharField("nom", max_length=60)
    tagline = models.CharField("accroche", max_length=140, blank=True)
    price_monthly = models.PositiveIntegerField(
        "prix mensuel", default=0, help_text="Montant entier, dans la devise de la formule (0 = gratuit).")
    currency = models.CharField("devise", max_length=3, default="XOF")
    max_members_per_tontine = models.PositiveIntegerField(
        "membres max. par tontine", help_text="Compte les membres actifs de chaque tontine organisée.")
    max_active_tontines = models.PositiveIntegerField(
        "tontines en cours max.", null=True, blank=True,
        help_text="Tontines organisées en brouillon, actives ou suspendues. Vide = illimité.")
    features = models.TextField(
        "fonctionnalités incluses", blank=True, help_text="Une par ligne. Seulement ce qui existe déjà.")
    upcoming_features = models.TextField(
        "fonctionnalités à venir", blank=True,
        help_text="Une par ligne. Affichées « bientôt » et jamais présentées comme incluses.")
    is_public = models.BooleanField("proposée à la vente", default=True)
    sort_order = models.PositiveSmallIntegerField("ordre d'affichage", default=0)
    # Préparé pour plus tard : non utilisé tant que ces offres ne sont pas ouvertes.
    annual_discount_percent = models.PositiveSmallIntegerField(
        "réduction annuelle (%)", default=0, help_text="Préparé pour l'offre annuelle. Non utilisé pour l'instant.")
    trial_days = models.PositiveSmallIntegerField(
        "jours d'essai", default=0, help_text="Préparé pour les essais gratuits. Non utilisé pour l'instant.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "price_monthly"]
        verbose_name = "formule"

    def __str__(self):
        return self.name

    @property
    def is_free(self):
        return self.price_monthly == 0

    def feature_list(self):
        return [line.strip() for line in self.features.splitlines() if line.strip()]

    def upcoming_list(self):
        return [line.strip() for line in self.upcoming_features.splitlines() if line.strip()]

    def clean(self):
        if self.price_monthly and self.max_members_per_tontine < 2:
            raise ValidationError("Une tontine a besoin d'au moins 2 membres.")


class BillingSettings(models.Model):
    """Réglages généraux (une seule ligne)."""

    grace_days = models.PositiveSmallIntegerField(
        "période de grâce (jours)", default=7,
        help_text="Après l'échéance, la formule reste active ce nombre de jours avant d'expirer.")
    period_days = models.PositiveSmallIntegerField(
        "durée d'un mois payé (jours)", default=30)

    class Meta:
        verbose_name = "réglages des abonnements"
        verbose_name_plural = "réglages des abonnements"

    def __str__(self):
        return "Réglages des abonnements"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class PaymentProvider(models.Model):
    """Prestataire de paiement. Les clés secrètes restent dans les variables
    d'environnement de l'API, jamais en base."""

    code = models.SlugField("code", max_length=30, unique=True)
    name = models.CharField("nom", max_length=60)
    is_enabled = models.BooleanField(
        "activé", default=False,
        help_text="À cocher seulement quand les clés sont configurées sur l'API et testées.")
    environment = models.CharField(
        "environnement", max_length=10, default="sandbox",
        choices=[("sandbox", "Test (sandbox)"), ("live", "Production")])
    methods = models.CharField(
        "moyens affichés", max_length=200, blank=True,
        help_text="Séparés par des virgules, par ex. MTN Mobile Money, Moov Money, Visa, Mastercard.")
    countries = models.CharField("pays", max_length=100, default="BJ")

    class Meta:
        verbose_name = "prestataire de paiement"
        verbose_name_plural = "prestataires de paiement"

    def __str__(self):
        return self.name

    def method_list(self):
        return [m.strip() for m in self.methods.split(",") if m.strip()]


class Subscription(models.Model):
    """Abonnement d'un compte (l'organisateur paie pour ses tontines)."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        PENDING = "PENDING", "En attente de paiement"
        EXPIRED = "EXPIRED", "Expirée"
        CANCELLED = "CANCELLED", "Renouvellement annulé"
        PAYMENT_FAILED = "PAYMENT_FAILED", "Paiement échoué"
        SUSPENDED = "SUSPENDED", "Suspendue"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="subscription", verbose_name="compte")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="subscriptions",
                             verbose_name="formule")
    status = models.CharField("statut", max_length=20, choices=Status.choices, default=Status.PENDING)
    current_period_start = models.DateTimeField("début de période", null=True, blank=True)
    current_period_end = models.DateTimeField("fin de période", null=True, blank=True)
    auto_renew = models.BooleanField("rappels de renouvellement", default=True)
    scheduled_plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        verbose_name="formule à l'échéance", help_text="Changement vers une formule inférieure, appliqué à l'échéance.")
    suspended_reason = models.CharField("motif de suspension", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "abonnement"

    def __str__(self):
        return f"{self.user} — {self.plan}"

    def grace_end(self, grace_days=None):
        if not self.current_period_end:
            return None
        if grace_days is None:
            grace_days = BillingSettings.load().grace_days
        return self.current_period_end + timedelta(days=grace_days)


class Payment(models.Model):
    """Paiement d'une formule. Une ligne par tentative, avec une référence
    unique. Seul le module de paiement de l'API le fait passer à « réussi »,
    après vérification auprès du prestataire."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "En attente"
        SUCCEEDED = "SUCCEEDED", "Réussi"
        FAILED = "FAILED", "Échoué"
        CANCELLED = "CANCELLED", "Annulé"

    class Kind(models.TextChoices):
        NEW = "NEW", "Souscription"
        RENEW = "RENEW", "Renouvellement"
        UPGRADE = "UPGRADE", "Formule supérieure"

    reference = models.CharField("référence", max_length=40, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payments",
                             verbose_name="compte")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="payments",
                             verbose_name="formule")
    kind = models.CharField("type", max_length=10, choices=Kind.choices)
    amount = models.PositiveIntegerField("montant")
    currency = models.CharField("devise", max_length=3, default="XOF")
    provider = models.ForeignKey(PaymentProvider, on_delete=models.PROTECT, related_name="payments",
                                 verbose_name="prestataire")
    provider_transaction_id = models.CharField("n° chez le prestataire", max_length=64, null=True, blank=True)
    provider_status = models.CharField("statut chez le prestataire", max_length=40, blank=True)
    payment_url = models.URLField("page de paiement", max_length=500, blank=True)
    idempotency_key = models.CharField(
        "clé d'idempotence", max_length=64, unique=True, null=True, blank=True,
        help_text="Identifiant de la demande de paiement : un même clic ne crée jamais deux paiements.")
    status = models.CharField("statut", max_length=12, choices=Status.choices, default=Status.PENDING)
    failure_reason = models.CharField("motif d'échec", max_length=255, blank=True)
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    confirmed_at = models.DateTimeField("confirmé le", null=True, blank=True)
    applied_at = models.DateTimeField(
        "appliqué à l'abonnement le", null=True, blank=True,
        help_text="Renseigné une seule fois : empêche d'activer deux fois le même paiement.")

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "paiement"
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "provider_transaction_id"],
                condition=models.Q(provider_transaction_id__isnull=False),
                name="payment_unique_provider_transaction",
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="payment_amount_positive"),
        ]

    def __str__(self):
        return self.reference

    @staticmethod
    def new_reference():
        return "CT-" + timezone.now().strftime("%y%m%d") + "-" + secrets.token_hex(5).upper()


class Invoice(models.Model):
    """Justificatif émis pour chaque paiement réussi (créé par l'API)."""

    number = models.CharField("numéro", max_length=30, unique=True)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="invoice",
                                   verbose_name="paiement")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invoices",
                             verbose_name="compte")
    plan_name = models.CharField("formule", max_length=60)
    amount = models.PositiveIntegerField("montant")
    currency = models.CharField("devise", max_length=3)
    period_start = models.DateTimeField("début de période")
    period_end = models.DateTimeField("fin de période")
    issued_at = models.DateTimeField("émis le", auto_now_add=True)

    class Meta:
        ordering = ["-issued_at"]
        verbose_name = "justificatif"

    def __str__(self):
        return self.number


class SubscriptionHistory(models.Model):
    """Historique d'un abonnement : chaque changement, avec son auteur."""

    class Action(models.TextChoices):
        CREATED = "CREATED", "Abonnement créé"
        ACTIVATED = "ACTIVATED", "Formule activée"
        RENEWED = "RENEWED", "Renouvelée"
        UPGRADED = "UPGRADED", "Formule supérieure"
        DOWNGRADE_SCHEDULED = "DOWNGRADE_SCHEDULED", "Changement prévu à l'échéance"
        DOWNGRADE_CANCELLED = "DOWNGRADE_CANCELLED", "Changement à l'échéance annulé"
        DOWNGRADED = "DOWNGRADED", "Formule inférieure appliquée"
        RENEWAL_CANCELLED = "RENEWAL_CANCELLED", "Renouvellement annulé"
        RENEWAL_RESUMED = "RENEWAL_RESUMED", "Renouvellement réactivé"
        EXPIRED = "EXPIRED", "Expirée"
        PAYMENT_FAILED = "PAYMENT_FAILED", "Paiement échoué"
        SUSPENDED = "SUSPENDED", "Suspendue"
        UNSUSPENDED = "UNSUSPENDED", "Suspension levée"

    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="history")
    action = models.CharField("action", max_length=30, choices=Action.choices)
    from_plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    to_plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                              related_name="+", help_text="Vide quand l'action vient du prestataire ou d'une tâche.")
    note = models.CharField("détail", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "historique d'abonnement"
        verbose_name_plural = "historique des abonnements"


class BillingAuditLog(models.Model):
    """Journal des interventions administratives sur la facturation.
    Jamais modifié ni supprimé depuis l'application."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+",
                              verbose_name="auteur")
    action = models.CharField("action", max_length=40)
    target = models.CharField("cible", max_length=120)
    message = models.CharField("détail", max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "journal d'administration"
        verbose_name_plural = "journal d'administration (facturation)"

    def __str__(self):
        return f"{self.action} — {self.target}"
