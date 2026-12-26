import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q


def generate_invite_code():
    """Code d'invitation court, lisible et sans caractères ambigus."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


class Tontine(models.Model):
    class Status(models.TextChoices):
        DRAFT = "BROUILLON", "Brouillon"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDUE", "Suspendue"
        COMPLETED = "TERMINEE", "Terminée"
        ARCHIVED = "ARCHIVEE", "Archivée"

    class Frequency(models.TextChoices):
        DAILY = "QUOTIDIENNE", "Quotidienne"
        WEEKLY = "HEBDOMADAIRE", "Hebdomadaire"
        MONTHLY = "MENSUELLE", "Mensuelle"
        CUSTOM = "PERSONNALISEE", "Personnalisée"

    class GroupType(models.TextChoices):
        FRIENDS = "AMIS", "Entre amis"
        MARKET = "MARCHE", "Au marché"
        FAMILY = "FAMILLE", "En famille"
        WORK = "TRAVAIL", "Au travail"

    name = models.CharField("nom", max_length=150)
    # Vide : non précisé. db_default : l'API NestJS ignore ce champ.
    group_type = models.CharField(
        "type de groupe", max_length=10, choices=GroupType.choices, blank=True, default="", db_default=""
    )
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_tontines",
        verbose_name="organisateur",
    )
    contribution_amount = models.DecimalField(
        "montant de la cotisation",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    currency = models.CharField("devise", max_length=3, default="XOF")
    frequency = models.CharField(
        "fréquence",
        max_length=20,
        choices=Frequency.choices,
        default=Frequency.MONTHLY,
    )
    interval_days = models.PositiveIntegerField(
        "intervalle en jours",
        null=True,
        blank=True,
        help_text="Uniquement pour une fréquence personnalisée.",
    )
    start_date = models.DateField("date du premier tour", null=True, blank=True)
    status = models.CharField(
        "statut",
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    invite_code = models.CharField(
        "code d'invitation",
        max_length=12,
        unique=True,
        default=generate_invite_code,
        editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def rhythm(self):
        """« par mois », « tous les 10 jours »..., à lire après le montant."""
        if self.frequency == self.Frequency.CUSTOM:
            return f"tous les {self.interval_days} jours"
        return {
            self.Frequency.DAILY: "par jour",
            self.Frequency.WEEKLY: "par semaine",
            self.Frequency.MONTHLY: "par mois",
        }[self.frequency]

    @property
    def accepts_members(self):
        """On peut rejoindre un groupe en préparation ou en cours, dans la limite de la formule."""
        return self.status in (self.Status.DRAFT, self.Status.ACTIVE, self.Status.SUSPENDED)

    def active_participations(self):
        return self.participations.filter(status=Participation.Status.ACTIVE)

    def due_date_for(self, index):
        """Date d'échéance du tour n° index + 1 (index commence à 0)."""
        start = self.start_date
        if self.frequency == self.Frequency.DAILY:
            return start + timedelta(days=index)
        if self.frequency == self.Frequency.WEEKLY:
            return start + timedelta(weeks=index)
        if self.frequency == self.Frequency.CUSTOM:
            return start + timedelta(days=index * (self.interval_days or 1))
        return add_months(start, index)


def add_months(value, months):
    """Ajoute des mois en conservant le jour quand il existe (31 → 30/28...)."""
    import calendar

    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


class Participation(models.Model):
    class Role(models.TextChoices):
        MEMBER = "MEMBRE", "Membre"
        COLLECTOR = "COLLECTEUR", "Collecteur"

    class Status(models.TextChoices):
        INVITED = "INVITE", "Invité"
        ACTIVE = "ACTIF", "Actif"
        LEFT = "PARTI", "Parti"

    tontine = models.ForeignKey(
        Tontine,
        on_delete=models.PROTECT,
        related_name="participations",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="participations_tontines",
        verbose_name="membre",
    )
    role = models.CharField(
        "rôle",
        max_length=12,
        choices=Role.choices,
        default=Role.MEMBER,
    )
    status = models.CharField(
        "statut",
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    position = models.PositiveIntegerField(
        "ordre de passage",
        null=True,
        blank=True,
    )
    joined_at = models.DateTimeField(auto_now_add=True)
    # Les tours dont chacun répond, quand le groupe change après le lancement.
    # Remplacement : l'ancien membre jusqu'à last_round, le nouveau dès first_round.
    # Arrivée : le nouveau dès first_round ; ceux qui ont déjà eu leur cagnotte sans
    # lui s'arrêtent à last_round et ne cotisent pas pour la sienne.
    first_round = models.PositiveIntegerField("premier tour", null=True, blank=True)
    last_round = models.PositiveIntegerField("dernier tour", null=True, blank=True)
    # Ce que le membre veut faire de sa cagnotte. Lui seul le voit.
    goal = models.CharField("projet", max_length=60, blank=True, default="", db_default="")

    class Meta:
        ordering = ["position", "joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tontine", "user"],
                name="unique_user_per_tontine",
            ),
            models.UniqueConstraint(
                fields=["tontine", "position"],
                condition=Q(position__isnull=False),
                name="unique_position_per_tontine",
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.tontine} ({self.role})"

    @property
    def can_set_goal(self):
        """Tant que la cagnotte n'a pas été remise."""
        return not self.rounds_won.filter(status=Round.Status.CLOSED).exists()

    def owed_rounds(self):
        """Les tours auxquels ce membre cotise (voir Round.members)."""
        rounds = self.tontine.rounds.filter(number__gte=self.first_round or 1)
        return rounds if self.last_round is None else rounds.filter(number__lte=self.last_round)

    def owes(self, number):
        """Cotise à ce tour : même règle que Round.members, sans requête."""
        return (
            (self.status == self.Status.ACTIVE or self.last_round is not None)
            and (self.first_round or 1) <= number
            and (self.last_round is None or number <= self.last_round)
        )

    @property
    def has_left(self):
        return self.status == self.Status.LEFT


class Round(models.Model):
    """Un tour de la tontine : une échéance et un bénéficiaire."""

    class Status(models.TextChoices):
        OPEN = "OUVERT", "Ouvert"
        CLOSED = "CLOTURE", "Clôturé"

    tontine = models.ForeignKey(
        Tontine,
        on_delete=models.PROTECT,
        related_name="rounds",
    )
    number = models.PositiveIntegerField("numéro")
    due_date = models.DateField("échéance")
    beneficiary = models.ForeignKey(
        Participation,
        on_delete=models.PROTECT,
        related_name="rounds_won",
        verbose_name="bénéficiaire",
    )
    status = models.CharField(
        "statut",
        max_length=10,
        choices=Status.choices,
        default=Status.OPEN,
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(
        "réception confirmée le", null=True, blank=True,
        help_text="Renseigné par le bénéficiaire quand il a bien reçu la cagnotte.",
    )
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_rounds",
    )

    class Meta:
        ordering = ["tontine", "number"]
        constraints = [
            models.UniqueConstraint(
                fields=["tontine", "number"],
                name="unique_round_number_per_tontine",
            ),
        ]

    def __str__(self):
        return f"{self.tontine} — tour {self.number}"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    def members(self):
        """Ceux qui doivent cotiser à ce tour, y compris un membre remplacé depuis."""
        return self.tontine.participations.filter(
            Q(status=Participation.Status.ACTIVE) | Q(last_round__isnull=False),
            Q(first_round__isnull=True) | Q(first_round__lte=self.number),
            Q(last_round__isnull=True) | Q(last_round__gte=self.number),
        )


class Contribution(models.Model):
    """Un versement d'un membre pour un tour, à confirmer par un collecteur.

    Un membre peut payer un tour en plusieurs versements ; le tour est payé
    quand le total confirmé atteint le montant de la cotisation.
    """

    class Status(models.TextChoices):
        PENDING = "EN_ATTENTE", "En attente de confirmation"
        CONFIRMED = "CONFIRMEE", "Confirmée"
        REJECTED = "REJETEE", "Rejetée"
        CANCELLED = "ANNULEE", "Annulée"

    class Method(models.TextChoices):
        CASH = "ESPECES", "Espèces"
        MOBILE_MONEY = "MOBILE_MONEY", "Mobile Money"
        BANK = "VIREMENT", "Virement bancaire"
        OTHER = "AUTRE", "Autre"

    round = models.ForeignKey(
        Round,
        on_delete=models.PROTECT,
        related_name="contributions",
        verbose_name="tour",
    )
    participation = models.ForeignKey(
        Participation,
        on_delete=models.PROTECT,
        related_name="contributions",
        verbose_name="membre",
    )
    amount = models.DecimalField("montant", max_digits=12, decimal_places=2)
    method = models.CharField(
        "moyen de paiement",
        max_length=15,
        choices=Method.choices,
        default=Method.CASH,
    )
    reference = models.CharField(
        "référence",
        max_length=100,
        blank=True,
        help_text="Ex. : identifiant de transaction Mobile Money.",
    )
    paid_on = models.DateField("date du paiement")
    status = models.CharField(
        "statut",
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_contributions",
        verbose_name="saisie par",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_contributions",
        verbose_name="vérifiée par",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField("motif du rejet", max_length=255, blank=True)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [
            # Une seule déclaration en attente par membre et par tour.
            models.UniqueConstraint(
                fields=["round", "participation"],
                condition=Q(status="EN_ATTENTE"),
                name="unique_pending_contribution_per_round",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="contribution_amount_positive",
            ),
        ]

    def __str__(self):
        return f"{self.participation.user} — {self.round} ({self.get_status_display()})"


class AuditLog(models.Model):
    """Journal d'audit : qui a fait quoi, quand. Jamais modifié ni supprimé."""

    class Action(models.TextChoices):
        TONTINE_CREATED = "TONTINE_CREEE", "Tontine créée"
        TONTINE_UPDATED = "TONTINE_MODIFIEE", "Tontine modifiée"
        TONTINE_ACTIVATED = "TONTINE_ACTIVEE", "Tontine lancée"
        TONTINE_SUSPENDED = "TONTINE_SUSPENDUE", "Tontine suspendue"
        TONTINE_RESUMED = "TONTINE_REPRISE", "Tontine reprise"
        TONTINE_COMPLETED = "TONTINE_TERMINEE", "Tontine terminée"
        TONTINE_ARCHIVED = "TONTINE_ARCHIVEE", "Tontine archivée"
        MEMBER_JOINED = "MEMBRE_AJOUTE", "Membre ajouté"
        MEMBER_JOINED_LATE = "MEMBRE_AJOUTE_EN_COURS", "Membre ajouté après le lancement"
        MEMBER_REMOVED = "MEMBRE_RETIRE", "Membre retiré"
        MEMBER_REPLACED = "MEMBRE_REMPLACE", "Membre remplacé"
        MEMBER_ROLE_CHANGED = "ROLE_MODIFIE", "Rôle modifié"
        ORDER_CHANGED = "ORDRE_MODIFIE", "Ordre de passage modifié"
        CONTRIBUTION_RECORDED = "COTISATION_SAISIE", "Cotisation saisie"
        CONTRIBUTION_CONFIRMED = "COTISATION_CONFIRMEE", "Cotisation confirmée"
        CONTRIBUTION_REJECTED = "COTISATION_REJETEE", "Cotisation rejetée"
        CONTRIBUTION_CANCELLED = "COTISATION_ANNULEE", "Cotisation annulée"
        ROUND_CLOSED = "TOUR_CLOTURE", "Tour clôturé"
        POT_RECEIVED = "CAGNOTTE_RECUE", "Cagnotte reçue"

    tontine = models.ForeignKey(
        Tontine,
        on_delete=models.PROTECT,
        related_name="audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="audit_logs",
        verbose_name="auteur",
    )
    action = models.CharField(max_length=30, choices=Action.choices)
    message = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.actor} : {self.message}"
