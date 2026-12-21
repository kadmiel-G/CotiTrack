from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    UserCreationForm,
)

from .models import User
from .profile_utils import format_phone, normalize_phone, validate_avatar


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
    """Profil public dans les tontines : photo, nom, bio, ville, téléphone."""

    avatar = forms.CharField(required=False, widget=forms.HiddenInput)
    remove_avatar = forms.BooleanField(required=False, label="Retirer la photo")

    class Meta:
        model = User
        fields = ("first_name", "last_name", "bio", "city", "phone", "sms_opt_in")
        labels = {
            "first_name": "Prénom",
            "last_name": "Nom",
            "bio": "Bio",
            "city": "Ville",
            "phone": "Téléphone",
            "sms_opt_in": "Recevoir les rappels et confirmations par SMS",
        }
        widgets = {"bio": forms.Textarea(attrs={"rows": 3, "maxlength": 160})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        attrs = {
            "first_name": {"autocomplete": "given-name"},
            "last_name": {"autocomplete": "family-name"},
            "city": {"autocomplete": "address-level2", "placeholder": "Cotonou"},
            "phone": {"autocomplete": "tel", "inputmode": "tel", "placeholder": "+229 01 97 00 00 00"},
            "bio": {"placeholder": "Ex. : Organisatrice de tontines au marché Dantokpa depuis 2018."},
        }
        for name, a in attrs.items():
            self.fields[name].widget.attrs.update(a)
        self.fields["bio"].help_text = "160 caractères au plus. Visible par les membres de tes tontines."
        self.fields["phone"].help_text = "Format international. Les numéros béninois commencent par 01."
        self.fields["sms_opt_in"].help_text = "Tu peux changer d'avis à tout moment."
        if self.instance.phone:
            self.initial["phone"] = format_phone(self.instance.phone)

    def clean_phone(self):
        value = normalize_phone(self.cleaned_data.get("phone", ""))
        if value and User.objects.filter(phone=value).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ce numéro est déjà utilisé par un autre compte.")
        return value

    def clean_avatar(self):
        value = self.cleaned_data.get("avatar", "")
        return validate_avatar(value) if value else ""

    def clean(self):
        data = super().clean()
        if data.get("sms_opt_in") and not data.get("phone"):
            self.add_error("phone", "Indique ton numéro pour recevoir les SMS.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("remove_avatar"):
            user.avatar = ""
        elif self.cleaned_data.get("avatar"):
            user.avatar = self.cleaned_data["avatar"]
        if "phone" in self.changed_data:
            user.phone_verified = False  # un nouveau numéro devra être vérifié
        if commit:
            user.save()
        return user


class EmailForm(forms.ModelForm):
    """Adresse e-mail du compte (Paramètres → Compte)."""

    email = forms.EmailField(required=True, label="Adresse e-mail")

    class Meta:
        model = User
        fields = ("email",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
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
