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
