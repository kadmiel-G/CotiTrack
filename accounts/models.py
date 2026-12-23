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

    # Vide : on affiche les initiales. Jamais choisi à la place de la personne.
    # db_default : l'API NestJS peut écrire dans la table sans connaître ce champ.
    portrait = models.CharField(
        max_length=20, choices=Portrait.choices, blank=True, default="", db_default=""
    )

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_guest(self):
        """Membre ajouté par un organisateur, sans accès à l'application."""
        return not self.has_usable_password()
