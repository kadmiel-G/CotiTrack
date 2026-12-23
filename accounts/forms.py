from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, UserCreationForm

from .models import User
from .names import available_username, to_username


class SignUpForm(UserCreationForm):
    """On tape son nom comme on veut ; l'identifiant de connexion en découle."""

    username = forms.CharField(
        max_length=150, label="Ton nom ou surnom",
        help_text="Celui que ton groupe connaît, par exemple Maman Rachidath.",
    )
    email = forms.EmailField(
        required=False, label="Adresse e-mail",
        help_text="Elle sert à retrouver ton compte si tu oublies ton mot de passe.",
    )

    class Meta:
        model = User
        fields = ("username", "email", "password1", "password2")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = (
            "Au moins 8 caractères, avec des lettres. N'y mets ni ton nom ni ton e-mail."
        )
        self.fields["password2"].help_text = ""
        self.fields["password1"].label = "Mot de passe"
        self.fields["password2"].label = "Confirmer le mot de passe"
        self.fields["username"].widget.attrs.update({"autocomplete": "username", "autofocus": True})
        self.fields["email"].widget.attrs.update({"autocomplete": "email"})

    def clean_username(self):
        typed = " ".join(self.cleaned_data["username"].split())
        username = to_username(typed)
        if username == typed:
            if User.objects.filter(username__iexact=username).exists():
                raise forms.ValidationError(
                    f"Ce nom est déjà pris. Essaie par exemple {available_username(typed)}."
                )
            return username
        # Nom avec des espaces ou des emojis : on le garde pour l'affichage.
        username = available_username(typed)
        if not username:
            raise forms.ValidationError("Écris ton nom avec au moins une lettre ou un chiffre.")
        self.instance.first_name = typed
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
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


class SocialNameForm(forms.Form):
    """Nom à afficher quand Google ou Apple n'en transmet pas."""

    name = forms.CharField(
        max_length=150, label="Ton nom ou surnom",
        help_text="Celui que ton groupe connaît, par exemple Maman Rachidath.",
        widget=forms.TextInput(attrs={"autocomplete": "name", "autofocus": True}),
    )

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not available_username(name):
            raise forms.ValidationError("Écris ton nom avec au moins une lettre ou un chiffre.")
        return name
