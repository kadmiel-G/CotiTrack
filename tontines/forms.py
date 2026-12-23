from datetime import timedelta

from django import forms
from django.utils import timezone

from accounts.models import User
from accounts.names import to_username

from .models import Contribution, Participation, Tontine
from .money import parse_thousands

CURRENCIES = [
    ("XOF", "Franc CFA (FCFA)"),
    ("XAF", "Franc CFA d'Afrique centrale (FCFA)"),
    ("NGN", "Naira (NGN)"),
    ("GHS", "Cedi (GHS)"),
    ("EUR", "Euro (EUR)"),
    ("USD", "Dollar (USD)"),
]


class AmountField(forms.DecimalField):
    """Comprend « 10.000 » et « 10 000 » comme dix mille."""

    def to_python(self, value):
        if isinstance(value, str):
            value = parse_thousands(value)
        return super().to_python(value)


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class TontineForm(forms.ModelForm):
    contribution_amount = AmountField(
        label="Montant de la cotisation", max_digits=12, decimal_places=2,
        widget=forms.NumberInput(attrs={"min": "1", "step": "1", "inputmode": "numeric"}),
    )

    class Meta:
        model = Tontine
        fields = (
            "group_type", "name", "description", "contribution_amount", "currency",
            "frequency", "interval_days", "start_date",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "start_date": DateInput(),
            "currency": forms.Select(choices=CURRENCIES),
        }
        labels = {"currency": "Devise"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Une devise plus rare, choisie avant cette liste, reste proposée.
        current = self.instance.currency
        if current not in dict(CURRENCIES):
            self.fields["currency"].widget.choices = [*CURRENCIES, (current, current)]
        self.fields["start_date"].required = True
        if self.instance.pk and not self.instance.is_draft:
            for name in ("contribution_amount", "currency", "frequency", "interval_days", "start_date"):
                self.fields[name].disabled = True

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if value not in dict(CURRENCIES) and value != self.instance.currency:
            raise forms.ValidationError("Choisis une devise de la liste.")
        return value

    def clean_start_date(self):
        value = self.cleaned_data.get("start_date")
        if value and "start_date" in self.changed_data and value < timezone.localdate() - timedelta(days=366):
            raise forms.ValidationError("Cette date remonte à plus d'un an. Vérifie l'année.")
        return value

    def clean_contribution_amount(self):
        value = self.cleaned_data.get("contribution_amount")
        if value is not None and value <= 0:
            raise forms.ValidationError("Le montant doit être supérieur à zéro.")
        return value

    def clean(self):
        data = super().clean()
        if data.get("frequency") == Tontine.Frequency.CUSTOM and not data.get("interval_days"):
            self.add_error("interval_days", "Indique l'intervalle en jours entre deux tours.")
        if data.get("frequency") != Tontine.Frequency.CUSTOM:
            data["interval_days"] = None
        return data


class GoalForm(forms.ModelForm):
    class Meta:
        model = Participation
        fields = ("goal",)
        labels = {"goal": "Avec ma cagnotte, je veux"}
        widgets = {"goal": forms.TextInput(attrs={"placeholder": "Ex. : acheter ma machine à coudre", "autocomplete": "off"})}


class JoinForm(forms.Form):
    code = forms.CharField(
        label="Code d'invitation",
        max_length=20,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ex. : K7M2QX9P"}),
    )


def find_member(name):
    """Compte actif, même si le nom est tapé avec des espaces (« Maman Rachidath »)."""
    return User.objects.filter(username__iexact=to_username(name), is_active=True).first()


class AddMemberForm(forms.Form):
    username = forms.CharField(label="Nom d'utilisateur du membre", max_length=150)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        user = find_member(username)
        if user is None:
            raise forms.ValidationError(
                "Aucun compte actif avec ce nom. Le membre doit d'abord s'inscrire, "
                "ou rejoindre avec le code d'invitation."
            )
        self.user = user
        return username


class AddGuestForm(forms.Form):
    name = forms.CharField(
        label="Nom de la personne", max_length=150,
        widget=forms.TextInput(attrs={"placeholder": "Ex. : Maman Léontine", "autocomplete": "off"}),
    )


class ReplaceMemberForm(forms.Form):
    """Le remplaçant a un compte (username), ou seulement un nom (name)."""

    username = forms.CharField(
        label="Son nom d'utilisateur, si la personne a un compte", max_length=150, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    name = forms.CharField(
        label="Ou son nom, si elle n'a pas de compte", max_length=150, required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ex. : Maman Léontine", "autocomplete": "off"}),
    )
    user = None

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if username:
            self.user = find_member(username)
            if self.user is None:
                raise forms.ValidationError("Aucun compte actif avec ce nom.")
        return username

    def clean(self):
        data = super().clean()
        if not self.errors and bool(data.get("username")) == bool(data.get("name")):
            raise forms.ValidationError("Remplis un seul des deux champs.")
        return data


class ContributionForm(forms.Form):
    participation = forms.ChoiceField(
        label="Membre",
        error_messages={"required": "Choisis le membre concerné.", "invalid_choice": "Choisis un membre de la liste."},
    )
    amount = AmountField(
        label="Montant", min_value=1, decimal_places=2, max_digits=12,
        widget=forms.NumberInput(attrs={"step": "1", "inputmode": "numeric"}),
    )
    method = forms.ChoiceField(label="Moyen de paiement", choices=Contribution.Method.choices)
    paid_on = forms.DateField(label="Date du paiement", widget=DateInput())
    reference = forms.CharField(
        label="Référence", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ex. : ID de transaction Mobile Money"}),
    )

    def __init__(self, *args, participations, default_amount=None, fixed_participation=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["participation"].choices = [("", "Choisis un membre")] + [
            (str(p.pk), f"{p.user.display_name} (moi)" if p.user_id == getattr(user, "pk", None) else p.user.display_name)
            for p in participations
        ]
        if fixed_participation is not None:
            self.fields["participation"].initial = str(fixed_participation.pk)
            self.fields["participation"].widget = forms.HiddenInput()
            self.fields["amount"].label = "Montant versé"
            self.fields["amount"].error_messages["required"] = "Écris le montant que tu as versé."
        self.fields["amount"].initial = int(default_amount) if default_amount else None
        self.fields["paid_on"].initial = timezone.localdate()


class RejectForm(forms.Form):
    reason = forms.CharField(label="Motif du rejet", max_length=255)
