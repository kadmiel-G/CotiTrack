from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm, PasswordChangeForm, PasswordResetForm, SetPasswordMixin, UserCreationForm,
)

from . import faces, recovery, throttle
from .models import User
from .names import available_username, has_phone_number, to_username

PHONE_AS_NAME = "Tout ton groupe verrait ce numéro. Écris plutôt ton nom ou ton surnom."


class SignUpForm(UserCreationForm):
    """On tape son nom comme on veut ; l'identifiant de connexion en découle."""

    phone_as_name = PHONE_AS_NAME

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
        if has_phone_number(typed):
            raise forms.ValidationError(PHONE_AS_NAME)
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

    def validate_password_for_user(self, user, password_field_name="password1"):
        # Le refus s'affiche sous le mot de passe, pas sous sa confirmation.
        super().validate_password_for_user(user, password_field_name)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.MEMBER
        if commit:
            user.save()
        return user


class LoginForm(AuthenticationForm):
    """Connexion par nom d'utilisateur, nom affiché ou adresse e-mail."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Nom ou mot de passe incorrect. Affiche le mot de passe pour le vérifier, ou essaie avec ton e-mail.",
    }

    def get_invalid_login_error(self):
        username = self.cleaned_data.get("username", "")
        if throttle.is_blocked("login", username, throttle.client_ip(self.request)):
            return forms.ValidationError(throttle.TOO_MANY, code="throttled")
        return super().get_invalid_login_error()


class RecoverForm(SetPasswordMixin, forms.Form):
    """Nouveau mot de passe grâce au code de secours."""

    identifier = forms.CharField(
        label="Ton nom d'utilisateur ou ton e-mail", max_length=254,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none", "autofocus": True}),
    )
    code = forms.CharField(
        label="Code de secours", max_length=30,
        help_text="Les 12 caractères notés à l'inscription. Les tirets et les majuscules ne comptent pas.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ex. : K7M2-QX9P-4HTB"}),
    )
    password1, password2 = SetPasswordMixin.create_password_fields(
        label1="Nouveau mot de passe", label2="Confirmer le nouveau mot de passe"
    )

    def __init__(self, request, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = "Au moins 8 caractères, avec des lettres. N'y mets pas ton nom."
        self.fields["password2"].help_text = ""

    def clean(self):
        self.validate_passwords()
        data = super().clean()
        if self.errors:
            return data
        ip = throttle.client_ip(self.request)
        if not throttle.allow("recovery", data["identifier"], ip):
            raise forms.ValidationError(throttle.TOO_MANY)
        self.user = recovery.find_user(data["identifier"], data["code"])
        if self.user is None:
            raise forms.ValidationError("Nom ou code de secours incorrect. Vérifie les deux, puis réessaie.")
        throttle.succeeded("recovery", data["identifier"], ip)
        self.validate_password_for_user(self.user, "password1")
        return data


class ResetPasswordForm(PasswordResetForm):
    """Envoie le lien de réinitialisation, en ignorant la casse de l'adresse."""

    def get_users(self, email):
        return super().get_users(email.strip())


class NameForm(forms.ModelForm):
    """Le nom que les autres membres voient. L'identifiant de connexion ne change pas."""

    first_name = forms.CharField(
        max_length=150, label="Ton nom ou surnom",
        help_text="Les membres de tes tontines voient ce nom.",
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )

    class Meta:
        model = User
        fields = ["first_name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["first_name"] = self.instance.display_name

    def clean_first_name(self):
        name = " ".join(self.cleaned_data["first_name"].split())
        if not any(c.isalnum() for c in name):
            raise forms.ValidationError("Écris ton nom avec au moins une lettre ou un chiffre.")
        if has_phone_number(name):
            raise forms.ValidationError(PHONE_AS_NAME)
        return name

    def save(self, commit=True):
        self.instance.last_name = ""  # le nom complet tient dans un seul champ
        return super().save(commit)


class CurrentPasswordMixin:
    """Redemande le mot de passe, avec la même limite d'essais que la connexion."""

    def check_current_password(self, user, password):
        ip = throttle.client_ip(self.request)
        if not throttle.allow("login", user.username, ip):
            raise forms.ValidationError(throttle.TOO_MANY)
        if not user.check_password(password):
            raise forms.ValidationError("Mot de passe incorrect.")
        throttle.succeeded("login", user.username, ip)
        return password


class EmailForm(CurrentPasswordMixin, forms.ModelForm):
    """L'e-mail permet de retrouver le compte : un téléphone prêté ne suffit pas pour le changer."""

    email = forms.EmailField(label="Adresse e-mail", widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = forms.CharField(
        label="Ton mot de passe actuel",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    class Meta:
        model = User
        fields = ["email"]

    def __init__(self, request, *args, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Un compte utilise déjà cette adresse e-mail.")
        return email

    def clean_password(self):
        return self.check_current_password(self.instance, self.cleaned_data["password"])


class ChangePasswordForm(CurrentPasswordMixin, PasswordChangeForm):
    def __init__(self, request, *args, **kwargs):
        self.request = request
        super().__init__(request.user, *args, **kwargs)
        self.fields["old_password"].label = "Ton mot de passe actuel"
        self.fields["old_password"].widget.attrs.pop("autofocus", None)
        self.fields["new_password1"].label = "Nouveau mot de passe"
        self.fields["new_password1"].help_text = "Au moins 8 caractères, avec des lettres. N'y mets pas ton nom."
        self.fields["new_password2"].label = "Confirmer le nouveau mot de passe"
        self.fields["new_password2"].help_text = ""

    def clean_old_password(self):
        return self.check_current_password(self.user, self.cleaned_data["old_password"])


class NotificationForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["notify_reminders", "notify_payments", "notify_activity"]


class PortraitForm(forms.Form):
    """Les pièces choisies dans l'éditeur ; cleaned_data["portrait"] est prêt à enregistrer."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in faces.FIELDS:
            self.fields[field.name] = forms.ChoiceField(choices=field.options)

    def clean(self):
        cleaned = super().clean()
        if not self.errors:
            cleaned["portrait"] = faces.encode(cleaned)
        return cleaned
