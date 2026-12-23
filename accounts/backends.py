from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from . import throttle
from .names import to_username


def find_account(identifier):
    """Compte désigné par un nom d'utilisateur, un nom tapé librement ou un e-mail."""
    User = get_user_model()
    identifier = identifier.strip()
    user = User.objects.filter(username=identifier).first()
    if user is not None:
        return user
    if "@" in identifier:
        matches = list(User.objects.filter(email__iexact=identifier)[:2])
    else:
        # « maman rachidath » ouvre le compte « Maman_Rachidath ».
        matches = list(User.objects.filter(username__iexact=to_username(identifier))[:2])
    # Pas de compte, ou adresse partagée par d'anciens comptes : on ne devine pas.
    return matches[0] if len(matches) == 1 else None


class UsernameOrEmailBackend(ModelBackend):
    """Connexion avec le nom d'utilisateur OU l'adresse e-mail.

    Pratique quand on a oublié son nom d'utilisateur : l'e-mail suffit.
    Le nom d'utilisateur est essayé en premier (il peut contenir un « @ »).
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        ip = throttle.client_ip(request)
        if not throttle.allow("login", username, ip):
            # Arrête aussi les autres backends : aucun mot de passe n'est vérifié.
            raise PermissionDenied
        user = self._check(request, username.strip(), password, **kwargs)
        if user is not None:
            throttle.succeeded("login", username, ip)
        return user

    def _check(self, request, username, password, **kwargs):
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None:
            return user
        candidate = find_account(username)
        if candidate and candidate.check_password(password) and self.user_can_authenticate(candidate):
            return candidate
        return None
