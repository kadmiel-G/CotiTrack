from django.contrib.auth.models import AbstractUser
from django.db import models

from .faces import validate_portrait


class User(AbstractUser):
    class Role(models.TextChoices):
        MEMBER = "MEMBER", "Membre"
        COLLECTOR = "COLLECTOR", "Collecteur"
        ADMIN = "ADMIN", "Administrateur"
        AUDITOR = "AUDITOR", "Auditeur"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.MEMBER,
    )

    class Portrait(models.TextChoices):
        """Visages dessinés de static/img/portraits.svg (la valeur est l'id du dessin)."""

        FOULARD = "foulard", "Foulard"
        VOILE = "voile", "Voile"
        TRESSES = "tresses", "Tresses"
        AFRO = "afro", "Afro"
        CARRE = "carre", "Carré"
        BARBE = "barbe", "Barbe"
        LUNETTES = "lunettes", "Lunettes"
        KUFI = "kufi", "Bonnet"

    # Un modèle ci-dessus, ou un visage composé (voir faces.py).
    # Vide : on affiche les initiales. Jamais choisi à la place de la personne.
    # db_default : l'API NestJS peut écrire dans la table sans connaître ce champ.
    portrait = models.CharField(
        max_length=20, validators=[validate_portrait], blank=True, default="", db_default=""
    )

    # Notifications : ce que la personne veut voir, et sa dernière lecture.
    notify_reminders = models.BooleanField("rappels d'échéance", default=True, db_default=True)
    notify_payments = models.BooleanField("paiements", default=True, db_default=True)
    notify_activity = models.BooleanField("vie du groupe", default=True, db_default=True)
    notifications_seen_at = models.DateTimeField(null=True, blank=True)

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_guest(self):
        """Membre ajouté par un organisateur, sans accès à l'application."""
        return not self.has_usable_password()


class RecoveryCode(models.Model):
    """Empreinte du code de secours d'un compte (voir accounts/recovery.py)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="recovery_code")
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now=True)


class LoginAttempt(models.Model):
    """Compteur d'essais de connexion (voir accounts/throttle.py)."""

    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(db_index=True)
