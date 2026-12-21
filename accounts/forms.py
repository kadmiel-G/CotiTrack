from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    UserCreationForm,
)

from .models import User


class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True, label="Adresse e-mail")

    class Meta:
        model = User
        fields = ("username", "email", "password1", "password2")
        labels = {"username": "Nom d'utilisateur"}
        help_texts = {"username": "Lettres, chiffres et @ . + - _ uniquement."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = "Au moins 8 caractères, pas uniquement des chiffres."
        self.fields["password1"].label = "Mot de passe"
        self.fields["password2"].label = "Confirmer le mot de passe"
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autofocus": True})
        self.fields["email"].widget.attrs.update({"autocomplete": "email"})

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte utilise déjà cette adresse e-mail.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.MEMBER
        if commit:
            user.save()
        return user


class LoginForm(AuthenticationForm):
    """Connexion par nom d'utilisateur ou adresse e-mail."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Identifiant ou mot de passe incorrect. Vérifie les deux, puis réessaie.",
    }


class ResetPasswordForm(PasswordResetForm):
    """Envoie le lien de réinitialisation, en ignorant la casse de l'adresse."""

    def get_users(self, email):
        return super().get_users(email.strip())


class ProfileForm(forms.ModelForm):
    """Informations personnelles modifiables depuis « Paramètres »."""

    email = forms.EmailField(required=True, label="Adresse e-mail")

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {"first_name": "Prénom", "last_name": "Nom"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].widget.attrs.update({"autocomplete": "given-name"})
        self.fields["last_name"].widget.attrs.update({"autocomplete": "family-name"})
        self.fields["email"].widget.attrs.update({"autocomplete": "email"})
        self.fields["email"].help_text = "Sert à récupérer ton mot de passe si tu l'oublies."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Un autre compte utilise déjà cette adresse e-mail.")
        return email


class ChangePasswordForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Mot de passe actuel"
        self.fields["new_password1"].label = "Nouveau mot de passe"
        self.fields["new_password1"].help_text = "Au moins 8 caractères, pas uniquement des chiffres."
        self.fields["new_password2"].label = "Confirmer le nouveau mot de passe"
        self.fields["old_password"].widget.attrs.pop("autofocus", None)
