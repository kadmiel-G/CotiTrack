import unicodedata

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.core.exceptions import PermissionDenied
from django.db.models import Case, IntegerField, Q, Value, When
from django.db.models.functions import Concat, Trim

from . import throttle
from .names import to_username


# Chaque homonyme coûte une vérification de mot de passe : on borne la liste.
MAX_NAMESAKES = 10


def find_accounts(identifier):
    """Comptes que peut désigner un nom d'utilisateur, un nom affiché ou un e-mail.

    Plusieurs personnes peuvent porter le même nom (« Maman Rachidath » et
    « Maman_Rachidath_2 ») : c'est le mot de passe ou le code qui les départage.
    """
    User = get_user_model()
    identifier = " ".join(unicodedata.normalize("NFKC", identifier).split())
    accounts = User.objects.exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
    if "@" in identifier:
        matches = list(accounts.filter(email__iexact=identifier)[:2])
        if matches:
            # Adresse partagée par d'anciens comptes : on ne devine pas.
            return matches if len(matches) == 1 else []
    username = to_username(identifier)
    if not username:
        return []
    return list(
        accounts.annotate(shown_name=Trim(Concat("first_name", Value(" "), "last_name")))
        .filter(Q(username__iexact=username) | Q(shown_name__iexact=identifier))
        .annotate(by_name=Case(When(username__iexact=username, then=0), default=1, output_field=IntegerField()))
        .order_by("by_name", "pk")[:MAX_NAMESAKES]
    )


def pick_account(identifier, matches_secret):
    """Le compte dont le secret correspond, ou None s'il n'y en a pas un seul."""
    found = [user for user in find_accounts(identifier) if matches_secret(user)]
    exact = [user for user in found if user.username == identifier.strip()]
    if exact:
        return exact[0]
    # Même nom et même mot de passe : on n'ouvre pas le compte de quelqu'un d'autre.
    return found[0] if len(found) == 1 else None


class UsernameOrEmailBackend(ModelBackend):
    """Connexion avec le nom d'utilisateur, le nom affiché OU l'adresse e-mail.

    On n'a pas à retenir l'identifiant exact (« Maman_Rachidath_2 »).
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
        return pick_account(
            username, lambda u: self.user_can_authenticate(u) and u.check_password(password)
        )
