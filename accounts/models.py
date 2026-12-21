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

    # --- Profil -----------------------------------------------------------------
    # Les valeurs par défaut existent aussi en base (db_default) : l'API NestJS,
    # qui partage la table, n'a rien à renseigner.
    phone = models.CharField(
        "téléphone", max_length=20, blank=True, default="", db_default="",
        help_text="Format international, ex. +2290197000000. Sert aux rappels par SMS.",
    )
    phone_verified = models.BooleanField("téléphone vérifié", default=False, db_default=False)
    sms_opt_in = models.BooleanField(
        "accepte les SMS", default=False, db_default=False,
        help_text="Rappels d'échéance et confirmations par SMS (consentement explicite).",
    )
    bio = models.CharField("bio", max_length=160, blank=True, default="", db_default="")
    city = models.CharField("ville", max_length=80, blank=True, default="", db_default="")
    # Photo de profil redimensionnée (256 px) et stockée en base sous forme de data URL :
    # pas de stockage de fichiers à prévoir chez l'hébergeur (disque éphémère sur Render).
    avatar = models.TextField("photo de profil", blank=True, default="", db_default="")

    @property
    def initials(self):
        if self.first_name:
            return (self.first_name[:1] + self.last_name[:1]).upper()
        return self.username[:2].upper()

    @property
    def display_name(self):
        return self.get_full_name() or self.username
