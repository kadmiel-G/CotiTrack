from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone

from .forms import LoginForm, PortraitForm, ResetPasswordForm, SignUpForm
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
        if user.first_name:
            messages.success(
                request, f"Bienvenue ! Pour te reconnecter, ton identifiant est {user.username}."
            )
        return redirect(request.GET.get("next") if _safe(request) else "dashboard")
    return render(request, "accounts/signup.html", {"form": form})


@login_required
def portrait(request):
    """Choisir le visage que les autres membres voient, ou garder ses initiales."""
    form = PortraitForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "C'est enregistré : ton groupe te voit comme ça.")
        return redirect("dashboard")
    return render(request, "accounts/portrait.html", {
        "portraits": User.Portrait.choices, "form": form, "chosen": request.user.portrait,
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
