from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .names import to_username


class UsernameOrEmailBackend(ModelBackend):
    """Connexion avec le nom d'utilisateur OU l'adresse e-mail.

    Pratique quand on a oublié son nom d'utilisateur : l'e-mail suffit.
    Le nom d'utilisateur est essayé en premier (il peut contenir un « @ »).
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        username = username.strip()
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is not None:
            return user
        User = get_user_model()
        if "@" in username:
            matches = list(User.objects.filter(email__iexact=username)[:2])
        else:
            # « maman rachidath » ouvre le compte « Maman_Rachidath ».
            matches = list(User.objects.filter(username__iexact=to_username(username))[:2])
        if len(matches) != 1:
            # Pas de compte, ou adresse partagée par d'anciens comptes : on ne devine pas.
            return None
        candidate = matches[0]
        if candidate.check_password(password) and self.user_can_authenticate(candidate):
            return candidate
        return None
