from django.contrib.auth.models import AbstractUser
from django.db import models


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

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_guest(self):
        """Membre ajouté par un organisateur, sans accès à l'application.

        Un compte Google ou Apple n'a pas de mot de passe non plus, mais il se connecte."""
        return not self.has_usable_password() and not self.socialaccount_set.exists()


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
