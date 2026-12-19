from django import forms
from django.utils import timezone

from accounts.models import User

from .models import Contribution, Tontine


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class TontineForm(forms.ModelForm):
    class Meta:
        model = Tontine
        fields = (
            "name", "description", "contribution_amount", "currency",
            "frequency", "interval_days", "start_date",
        )
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "start_date": DateInput(),
            "contribution_amount": forms.NumberInput(attrs={"min": "1", "step": "1", "inputmode": "numeric"}),
        }
        labels = {"currency": "Devise (code ISO, ex. XOF)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["contribution_amount"].required = True
        self.fields["start_date"].required = True
        if self.instance.pk and not self.instance.is_draft:
            for name in ("contribution_amount", "currency", "frequency", "interval_days", "start_date"):
                self.fields[name].disabled = True

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise forms.ValidationError("Utilise un code de devise à 3 lettres (XOF, XAF, EUR…).")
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


class JoinForm(forms.Form):
    code = forms.CharField(
        label="Code d'invitation",
        max_length=12,
        widget=forms.TextInput(attrs={"autocomplete": "off", "placeholder": "Ex. : K7M2QX9P"}),
    )


class AddMemberForm(forms.Form):
    username = forms.CharField(label="Nom d'utilisateur du membre", max_length=150)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        user = User.objects.filter(username__iexact=username, is_active=True).first()
        if user is None:
            raise forms.ValidationError(
                "Aucun compte actif avec ce nom. Le membre doit d'abord s'inscrire, "
                "ou rejoindre avec le code d'invitation."
            )
        self.user = user
        return username


class ContributionForm(forms.Form):
    participation = forms.ChoiceField(label="Membre")
    amount = forms.DecimalField(
        label="Montant", min_value=1, decimal_places=2, max_digits=12,
        widget=forms.NumberInput(attrs={"step": "1", "inputmode": "numeric"}),
    )
    method = forms.ChoiceField(label="Moyen de paiement", choices=Contribution.Method.choices)
    paid_on = forms.DateField(label="Date du paiement", widget=DateInput())
    reference = forms.CharField(
        label="Référence", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "Ex. : ID de transaction Mobile Money"}),
    )

    def __init__(self, *args, participations, default_amount=None, fixed_participation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["participation"].choices = [(str(p.pk), p.user.username) for p in participations]
        if fixed_participation is not None:
            self.fields["participation"].initial = str(fixed_participation.pk)
            self.fields["participation"].widget = forms.HiddenInput()
        self.fields["amount"].initial = int(default_amount) if default_amount else None
        self.fields["paid_on"].initial = timezone.localdate()


class RejectForm(forms.Form):
    reason = forms.CharField(label="Motif du rejet", max_length=255)
