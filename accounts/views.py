from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.http import QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from . import faces, recovery, throttle
from .forms import (
    ChangePasswordForm, EmailForm, LoginForm, NameForm, NotificationForm, PortraitForm, RecoverForm,
    ResetPasswordForm, SignUpForm,
)
from .models import User


def remember_device(request):
    """« Rester connecté sur cet appareil » : 48 heures au plus si la case est
    cochée, sinon fin de session à la fermeture du navigateur ou de l'app."""
    if request.POST.get("remember"):
        # Échéance fixe : 48 h après la connexion, sans prolongation.
        request.session.set_expiry(timezone.now() + timedelta(hours=settings.REMEMBER_ME_HOURS))
    else:
        request.session.set_expiry(0)


def home(request):
    """L'entrée de l'application : mon espace si je suis connecté, sinon l'inscription."""
    return redirect("dashboard" if request.user.is_authenticated else "signup")


def discover(request):
    """La page de présentation, pour qui veut découvrir CotiTrack avant de s'inscrire."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "accounts/home.html")


@never_cache
@sensitive_post_parameters()
def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignUpForm(request.POST or None)
    invited = _invited_tontine(request)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        remember_device(request)
        if user.first_name:
            messages.success(
                request, f"Bienvenue ! Pour te reconnecter, ton identifiant est {user.username}."
            )
        target = request.GET.get("next") if _safe(request) else reverse("dashboard")
        if invited:
            target = _join_invited(request, user, invited)
        # Le visage est proposé une fois, avec « Plus tard ».
        target = f"{reverse('portrait')}?{urlencode({'bienvenue': 1, 'next': target})}"
        if user.email and settings.EMAIL_ENABLED:
            return redirect(target)
        # Sans e-mail, ce code est le seul moyen de retrouver le compte.
        return _show_code(request, user, target)
    return render(request, "accounts/signup.html", {"form": form, "invited": invited})


def _invited_tontine(request):
    """La tontine d'un lien d'invitation, si l'inscription en vient et qu'on peut encore la rejoindre."""
    from tontines.services import find_by_code

    target = urlsplit(request.GET.get("next", "")) if _safe(request) else None
    if not target or target.path != reverse("tontine_join"):
        return None
    tontine = find_by_code(QueryDict(target.query).get("code"))
    return tontine if tontine and tontine.accepts_members else None


def _join_invited(request, user, tontine):
    """Le bouton « Créer mon compte et rejoindre » fait les deux. Renvoie la page suivante."""
    from tontines.services import join_by_code

    try:
        join_by_code(user, tontine.invite_code)
    except ValidationError as exc:
        messages.error(request, f"Ton compte est créé, mais tu n'as pas pu rejoindre « {tontine.name} ». {' '.join(exc.messages)}")
        return reverse("dashboard")
    messages.success(request, f"Bienvenue dans « {tontine.name} » !", extra_tags="fx-join")
    return reverse("tontine_detail", args=[tontine.pk])


@login_required
def portrait(request):
    """Composer le visage que les autres membres voient, ou garder ses initiales."""
    user = request.user
    target = request.GET.get("next") if _safe(request) else reverse("dashboard")
    form = PortraitForm(request.POST if request.POST.get("action") != "initials" else None)
    if request.method == "POST":
        initials = request.POST.get("action") == "initials"
        if initials or form.is_valid():
            user.portrait = "" if initials else form.cleaned_data["portrait"]
            user.save(update_fields=["portrait"])
            messages.success(request, "C'est enregistré : ton groupe te voit comme ça.")
            return redirect(target)
    parts = faces.parts_of(request.GET.get("modele") or user.portrait)
    keep = request.GET.copy()
    keep.pop("modele", None)
    return render(request, "accounts/portrait.html", {
        "portraits": User.Portrait.choices, "parts": parts, "groups": faces.editor_groups(parts),
        "editor_data": faces.editor_data(), "invalid": request.method == "POST",
        "welcome": "bienvenue" in request.GET, "target": target,
        "preset_query": f"{keep.urlencode()}&" if keep else "",
    })


# --- Profil, paramètres et aide ---

@login_required
def profile(request):
    """Mon nom, mon visage et mes chiffres. Visible par moi seul."""
    from tontines.models import Contribution, Participation, Tontine

    user = request.user
    form = NameForm(request.POST or None, instance=user)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Ton nom est enregistré.")
            return redirect("profile")
        user.refresh_from_db()  # la page garde le nom actuel si la saisie est refusée
    confirmed = Contribution.objects.filter(
        participation__user=user, status=Contribution.Status.CONFIRMED
    )
    return render(request, "accounts/profile.html", {
        "form": form,
        "active_count": Participation.objects.filter(
            user=user, status=Participation.Status.ACTIVE, tontine__status=Tontine.Status.ACTIVE
        ).count(),
        "organized_count": Tontine.objects.filter(created_by=user).count(),
        "confirmed_count": confirmed.count(),
        "on_time_count": confirmed.filter(paid_on__lte=F("round__due_date")).count(),
    })


@never_cache
@sensitive_post_parameters()
@login_required
def account_settings(request):
    """Affichage (gardé sur l'appareil), notifications, e-mail et mot de passe."""
    action = request.POST.get("action") if request.method == "POST" else None
    # Une copie : une saisie refusée ne doit pas changer request.user.
    email_form = EmailForm(
        request, request.POST if action == "email" else None,
        instance=User.objects.get(pk=request.user.pk), prefix="email",
    )
    password_form = ChangePasswordForm(request, request.POST if action == "password" else None)
    if action == "notifications":
        NotificationForm(request.POST, instance=request.user).save()
        messages.success(request, "Tes notifications sont réglées.")
        return redirect("settings")
    if action == "email" and email_form.is_valid():
        email_form.save()
        messages.success(request, "Ton adresse e-mail est enregistrée.")
        return redirect("settings")
    if action == "password" and password_form.is_valid():
        # Les autres appareils sont déconnectés, celui-ci reste ouvert.
        update_session_auth_hash(request, password_form.save())
        messages.success(request, "Ton mot de passe est changé.")
        return redirect("settings")
    return render(request, "accounts/settings.html", {
        "email_form": email_form, "password_form": password_form,
        "email_enabled": settings.EMAIL_ENABLED,
        "can_use_recovery": recovery.can_use(request.user),
        "has_recovery": hasattr(request.user, "recovery_code"),
    })


@login_required
def help_page(request):
    return render(request, "accounts/help.html", {
        "support_whatsapp": settings.SUPPORT_WHATSAPP,
        "help_text": "Bonjour, j'ai besoin d'aide sur CotiTrack.",
    })


def _safe(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.GET.get("next")
    return bool(target) and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        remember_device(self.request)
        return response


# --- Code de secours : retrouver son compte sans e-mail ---

def _show_code(request, user, target):
    """Affiche un nouveau code. C'est la seule fois où il est visible."""
    return render(request, "accounts/recovery_code.html", {
        "code": recovery.create_code(user), "account": user, "target": target,
    })


@never_cache
@sensitive_post_parameters()
@login_required
def recovery_code(request):
    user = request.user
    if not recovery.can_use(user):
        messages.error(request, "Ce compte n'utilise pas de code de secours.")
        return redirect("dashboard")
    error = ""
    if request.method == "POST":
        # Le mot de passe est redemandé : un téléphone prêté ne suffit pas.
        ip = throttle.client_ip(request)
        if not throttle.allow("login", user.username, ip):
            error = throttle.TOO_MANY
        elif user.check_password(request.POST.get("password", "")):
            throttle.succeeded("login", user.username, ip)
            return _show_code(request, user, reverse("dashboard"))
        else:
            error = "Mot de passe incorrect."
    return render(request, "accounts/recovery_code_new.html", {
        "error": error, "has_code": hasattr(user, "recovery_code"),
    })


@never_cache
@sensitive_post_parameters()
def recover(request):
    """Mot de passe oublié : nom + code de secours + nouveau mot de passe."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RecoverForm(request, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.user
        with transaction.atomic():
            # Les sessions ouvertes avec l'ancien mot de passe sont fermées.
            form.set_password_and_save(user, "password1")
            # Un code ne sert qu'une fois.
            user.recovery_code.delete()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.session.set_expiry(0)
        messages.success(request, "Ton mot de passe est changé. Voici ton nouveau code de secours.")
        return _show_code(request, user, reverse("dashboard"))
    return render(request, "accounts/recover.html", {"form": form})


# --- Mot de passe oublié : un e-mail avec un lien (et le rappel du nom d'utilisateur) ---

class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/email/password_reset.txt"
    subject_template_name = "accounts/email/password_reset_subject.txt"
    form_class = ResetPasswordForm
    success_url = reverse_lazy("password_reset_done")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["email_enabled"] = settings.EMAIL_ENABLED
        context["support_whatsapp"] = settings.SUPPORT_WHATSAPP
        context["help_text"] = "Bonjour, j'ai oublié mon mot de passe CotiTrack."
        return context

    def post(self, request, *args, **kwargs):
        if not settings.EMAIL_ENABLED:
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("password_reset_complete")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["new_password1"].label = "Nouveau mot de passe"
        form.fields["new_password1"].help_text = "Au moins 8 caractères, pas uniquement des chiffres."
        form.fields["new_password2"].label = "Confirmer le nouveau mot de passe"
        return form


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"
