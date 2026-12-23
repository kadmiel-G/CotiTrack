"""Les deux écrans qui peuvent suivre un retour de Google ou d'Apple."""
from allauth.account.adapter import get_adapter as get_account_adapter
from allauth.socialaccount.adapter import get_adapter as get_social_adapter
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters

from . import social, throttle
from .forms import SocialNameForm
from .models import RecoveryCode, User

MAX_TRIES = 5


def _expired(request):
    messages.error(request, "Ce lien a expiré. Recommence la connexion.")
    return redirect("login")


def _finish(request, sociallogin, user):
    social.clear_pending(request)
    get_account_adapter().login(request, user)
    target = sociallogin.state.get("next") or ""
    if url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect("dashboard")


def _find_by_password(request, users, password):
    """Le compte ouvert par ce mot de passe, avec la même limite d'essais que la connexion."""
    ip = throttle.client_ip(request)
    blocked = False
    for user in users:
        if not throttle.allow("login", user.username, ip):
            blocked = True
        elif user.check_password(password):
            throttle.succeeded("login", user.username, ip)
            return user, False
    return None, blocked


def cancelled(request):
    return redirect("login")


def choose_name(request):
    """Google ou Apple n'a pas transmis de nom : on le demande."""
    sociallogin = social.get_pending(request)
    if sociallogin is None:
        return _expired(request)
    # L'adresse a pu être prise entre-temps : on repasse alors par le début.
    email = social.verified_email(sociallogin)
    if email and User.objects.filter(email__iexact=email).exists():
        return _expired(request)
    form = SocialNameForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        sociallogin.user.first_name = form.cleaned_data["name"]
        sociallogin.user.last_name = ""
        with transaction.atomic():
            user = get_social_adapter().save_user(request, sociallogin)
        return _finish(request, sociallogin, user)
    return render(request, "accounts/social_name.html", {"form": form, "provider": sociallogin.provider.name})


@sensitive_post_parameters("password")
def link_account(request):
    """L'adresse appartient déjà à un compte : on demande son mot de passe.

    Un compte créé par mot de passe n'a jamais prouvé son adresse. Le relier sans
    vérification laisserait entrer celui qui l'aurait créé avec l'adresse d'un autre.
    """
    sociallogin = social.get_pending(request)
    if sociallogin is None:
        return _expired(request)
    email = social.verified_email(sociallogin)
    users = list(User.objects.filter(email__iexact=email, is_active=True)) if email else []
    # Mot de passe oublié : possible si Google ou Apple gère lui-même la boîte e-mail,
    # comme avec un lien reçu par e-mail. Jamais pour un compte d'administration.
    can_reset = (
        len(users) == 1
        and not users[0].is_staff
        and social.provider_owns_address(sociallogin)
    )
    error = ""
    if request.method == "POST":
        if "forgot" in request.POST and can_reset:
            user = users[0]
            with transaction.atomic():
                # L'ancien mot de passe, le code de secours et les sessions ouvertes ne marchent plus.
                user.set_unusable_password()
                user.save(update_fields=["password"])
                RecoveryCode.objects.filter(user=user).delete()
                sociallogin.connect(request, user)
            messages.success(
                request, f"Compte retrouvé. Connecte-toi désormais avec {sociallogin.provider.name}."
            )
            return _finish(request, sociallogin, user)
        password = request.POST.get("password", "")
        user, blocked = _find_by_password(request, users, password)
        if user:
            sociallogin.connect(request, user)
            messages.success(
                request, f"C'est relié : tu peux maintenant te connecter avec {sociallogin.provider.name}."
            )
            return _finish(request, sociallogin, user)
        if social.count_try(request) >= MAX_TRIES:
            social.clear_pending(request)
            messages.error(request, "Trop d'essais. Recommence la connexion.")
            return redirect("login")
        error = throttle.TOO_MANY if blocked else "Mot de passe incorrect."
    return render(request, "accounts/social_link.html", {
        "email": email, "provider": sociallogin.provider.name, "error": error, "can_reset": can_reset,
    })
