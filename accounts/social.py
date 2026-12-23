"""Inscription et connexion avec Google ou Apple (django-allauth).

allauth gère l'échange sécurisé avec Google et Apple. Ici, on décide seulement
quoi faire de la personne reconnue : la connecter, créer son compte, lui demander
son nom, ou lui demander de prouver qu'un compte existant est bien le sien.
"""
import logging
import time

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialApp, SocialLogin
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from .models import User
from .names import available_username

logger = logging.getLogger(__name__)

PENDING_KEY = "social_pending"
PENDING_SECONDS = 15 * 60


# --- Connexion en attente (nom à choisir ou compte à relier) ---------------------

def set_pending(request, sociallogin):
    request.session[PENDING_KEY] = {"login": sociallogin.serialize(), "at": time.time(), "tries": 0}


def get_pending(request):
    data = request.session.get(PENDING_KEY)
    if not data or time.time() - data["at"] > PENDING_SECONDS:
        clear_pending(request)
        return None
    return SocialLogin.deserialize(data["login"])


def clear_pending(request):
    request.session.pop(PENDING_KEY, None)


def count_try(request):
    """Compte un mot de passe erroné et renvoie le nombre d'essais."""
    data = request.session[PENDING_KEY]
    data["tries"] += 1
    request.session.modified = True
    return data["tries"]


# --- À qui appartient l'adresse e-mail ? -----------------------------------------

def verified_email(sociallogin):
    return next((e.email.lower() for e in sociallogin.email_addresses if e.verified), "")


def provider_owns_address(sociallogin):
    """Vrai si Google ou Apple gère lui-même cette boîte e-mail. Pour une autre
    adresse, elle a été vérifiée un jour, mais a pu changer de propriétaire."""
    domain = verified_email(sociallogin).rpartition("@")[2]
    if sociallogin.account.provider == "google":
        return domain in {"gmail.com", "googlemail.com"} or bool(sociallogin.account.extra_data.get("hd"))
    return domain in {"icloud.com", "me.com", "mac.com"}


def login_url(sociallogin_state):
    next_url = (sociallogin_state or {}).get("next")
    return reverse("login") + (f"?{urlencode({'next': next_url})}" if next_url else "")


class AccountAdapter(DefaultAccountAdapter):
    def login(self, request, user):
        from .views import keep_signed_in

        super().login(request, user)
        keep_signed_in(request)

    def populate_username(self, request, user):
        user.username = available_username(user.get_full_name())

    def add_message(self, *args, **kwargs):
        """Pas de messages génériques d'allauth (« Connexion réussie en tant que… »)."""

    def respond_user_inactive(self, request, user):
        messages.error(request, "Ce compte est désactivé. Contacte l'administrateur de CotiTrack.")
        return redirect("login")


class SocialAdapter(DefaultSocialAccountAdapter):
    def get_app(self, request, provider, client_id=None):
        try:
            return super().get_app(request, provider, client_id=client_id)
        except SocialApp.DoesNotExist:
            raise Http404("Ce mode de connexion n'est pas activé.")

    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        user.first_name = " ".join(user.first_name.split())[:150]
        user.last_name = " ".join(user.last_name.split())[:150]
        # Une adresse non vérifiée ne prouve rien : on ne la garde pas.
        sociallogin.email_addresses = [e for e in sociallogin.email_addresses if e.verified]
        user.email = verified_email(sociallogin)
        return user

    def pre_social_login(self, request, sociallogin):
        clear_pending(request)
        sociallogin.state["process"] = "login"
        if sociallogin.is_existing:
            return
        email = verified_email(sociallogin)
        if email:
            # Adresse déjà vérifiée par Google ou Apple : même personne, second bouton.
            owner = EmailAddress.objects.filter(email__iexact=email, verified=True).select_related("user").first()
            if owner:
                sociallogin.connect(request, owner.user)
                return
            # Adresse seulement tapée à l'inscription : il faut le prouver.
            if User.objects.filter(email__iexact=email).exists():
                set_pending(request, sociallogin)
                raise ImmediateHttpResponse(redirect("social_link"))
        if not available_username(sociallogin.user.get_full_name()):
            set_pending(request, sociallogin)
            raise ImmediateHttpResponse(redirect("social_name"))

    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        state = (extra_context or {}).get("state")
        if error == "cancelled":
            messages.info(request, f"Connexion avec {provider.name} annulée.")
        else:
            logger.warning("Connexion %s refusée : %s %s", provider.id, error, exception or "")
            messages.error(
                request, f"La connexion avec {provider.name} n'a pas abouti. Réessaie, ou utilise ton mot de passe."
            )
        raise ImmediateHttpResponse(redirect(login_url(state)))
