from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone

from .forms import ChangePasswordForm, EmailForm, LoginForm, ProfileForm, ResetPasswordForm, SignUpForm
from .profile_utils import format_phone


def remember_device(request):
    """« Rester connecté sur cet appareil » : 48 heures au plus si la case est
    cochée, sinon fin de session à la fermeture du navigateur ou de l'app."""
    if request.POST.get("remember"):
        # Échéance fixe : 48 h après la connexion, sans prolongation.
        request.session.set_expiry(timezone.now() + timedelta(hours=settings.REMEMBER_ME_HOURS))
    else:
        request.session.set_expiry(0)


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "accounts/home.html")


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        remember_device(request)
        return redirect(request.GET.get("next") if _safe(request) else "dashboard")
    return render(request, "accounts/signup.html", {"form": form})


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


# --- Profil et paramètres -------------------------------------------------------

@login_required
def profile(request):
    """Profil « créateur » : photo, identité, badges, chiffres, fiabilité, tontines organisées."""
    from billing.services import effective_plan
    from tontines.models import Contribution, Participation, Tontine

    user = request.user
    participations = list(
        Participation.objects.filter(user=user)
        .exclude(status=Participation.Status.LEFT)
        .select_related("tontine")
    )
    confirmed = Contribution.objects.filter(participation__user=user, status=Contribution.Status.CONFIRMED)
    confirmed_count = confirmed.count()
    on_time = confirmed.filter(paid_on__lte=F("round__due_date")).count()
    # Ponctualité : part des cotisations confirmées payées au plus tard à l'échéance du tour.
    punctuality = round(on_time * 100 / confirmed_count) if confirmed_count else None
    organized = list(Tontine.objects.filter(created_by=user).order_by("-created_at")[:6])
    organized_total = Tontine.objects.filter(created_by=user).count()

    badges = []
    if organized_total:
        badges.append(("Organisateur", "primary"))
    if punctuality is not None and punctuality >= 90 and confirmed_count >= 3:
        badges.append(("Payeur ponctuel", "success"))
    if user.phone_verified:
        badges.append(("Téléphone vérifié", "success"))

    return render(request, "accounts/profile.html", {
        "active_tontines": sum(1 for p in participations if p.tontine.status == Tontine.Status.ACTIVE),
        "all_tontines": len(participations),
        "organized": organized,
        "organized_total": organized_total,
        "confirmed_count": confirmed_count,
        "pending_count": Contribution.objects.filter(
            participation__user=user, status=Contribution.Status.PENDING
        ).count(),
        "punctuality": punctuality,
        "plan": effective_plan(user),
        "badges": badges,
        "phone_display": format_phone(user.phone),
        "missing": [label for label, ok in (
            ("photo", user.avatar), ("nom", user.first_name), ("téléphone", user.phone)) if not ok],
    })


@login_required
def profile_edit(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Ton profil a été mis à jour.")
        return redirect("profile")
    return render(request, "accounts/profile_edit.html", {"form": form})


@login_required
def settings_view(request):
    """Paramètres : apparence (sur l'appareil), e-mail du compte, mot de passe."""
    email_form = EmailForm(instance=request.user)
    password_form = ChangePasswordForm(request.user)

    if request.method == "POST":
        if request.POST.get("form") == "email":
            email_form = EmailForm(request.POST, instance=request.user)
            if email_form.is_valid():
                email_form.save()
                messages.success(request, "Ton adresse e-mail a été enregistrée.")
                return redirect("settings")
        elif request.POST.get("form") == "password":
            password_form = ChangePasswordForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)  # reste connecté sur cet appareil
                messages.success(request, "Ton mot de passe a été changé.")
                return redirect("settings")

    return render(request, "accounts/settings.html", {
        "email_form": email_form,
        "password_form": password_form,
    })
