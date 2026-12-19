import os

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User


class Command(BaseCommand):
    help = (
        "Crée le compte administrateur décrit par DJANGO_SUPERUSER_USERNAME, "
        "DJANGO_SUPERUSER_EMAIL et DJANGO_SUPERUSER_PASSWORD, s'il n'existe pas."
    )

    def handle(self, *args, **options):
        username = os.getenv("DJANGO_SUPERUSER_USERNAME", "").strip()
        password = os.getenv("DJANGO_SUPERUSER_PASSWORD", "")
        email = os.getenv("DJANGO_SUPERUSER_EMAIL", "").strip()
        if not username or not password:
            raise CommandError("DJANGO_SUPERUSER_USERNAME et DJANGO_SUPERUSER_PASSWORD sont requis.")
        if len(password) < 12:
            raise CommandError("Le mot de passe administrateur doit faire au moins 12 caractères.")
        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Le compte « {username} » existe déjà : rien à faire.")
            return
        User.objects.create_superuser(
            username=username, email=email, password=password, role=User.Role.ADMIN
        )
        self.stdout.write(self.style.SUCCESS(f"Compte administrateur « {username} » créé."))
