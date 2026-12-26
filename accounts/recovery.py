"""Code de secours : retrouver son compte sans e-mail."""

import re
import secrets

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password

from .backends import pick_account
from .models import RecoveryCode

# Sans caractères ambigus (0/O, 1/I), pour être recopié à la main.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def can_use(user):
    """Ni pour un membre sans compte, ni pour un compte d'administration."""
    return user.has_usable_password() and not user.is_staff and not user.is_superuser


def should_suggest(user):
    """Personne sans code, et sans e-mail pour recevoir un lien."""
    return (
        can_use(user)
        and not (user.email and settings.EMAIL_ENABLED)
        and not RecoveryCode.objects.filter(user=user).exists()
    )


def create_code(user):
    """Remplace le code précédent. Le code n'est affiché qu'une fois : seule son empreinte est gardée."""
    raw = "".join(secrets.choice(ALPHABET) for _ in range(12))
    RecoveryCode.objects.update_or_create(user=user, defaults={"code_hash": make_password(raw)})
    return "-".join(raw[i:i + 4] for i in range(0, 12, 4))


def find_user(identifier, code):
    """Le compte correspondant, ou None sans dire lequel des deux est faux."""
    cleaned = re.sub(r"[^A-Z0-9]", "", code.upper())
    checked = False

    def matches(user):
        nonlocal checked
        saved = RecoveryCode.objects.filter(user=user).first()
        if saved is None or not user.is_active or not can_use(user):
            return False
        checked = True
        return check_password(cleaned, saved.code_hash)

    user = pick_account(identifier, matches)
    if not checked:
        make_password(cleaned)  # même durée de réponse, que le compte existe ou non
    return user
