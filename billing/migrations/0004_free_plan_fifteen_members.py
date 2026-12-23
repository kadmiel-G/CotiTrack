"""Formule Gratuit : 15 membres par tontine au lieu de 10.

Ne change la valeur que si elle est encore celle d'origine (10) : une limite
déjà réglée dans l'administration n'est jamais écrasée."""

from django.db import migrations


def raise_limit(apps, schema_editor):
    Plan = apps.get_model("billing", "SubscriptionPlan")
    Plan.objects.filter(code="FREE", max_members_per_tontine=10).update(max_members_per_tontine=15)


def lower_limit(apps, schema_editor):
    Plan = apps.get_model("billing", "SubscriptionPlan")
    Plan.objects.filter(code="FREE", max_members_per_tontine=15).update(max_members_per_tontine=10)


class Migration(migrations.Migration):
    dependencies = [("billing", "0003_free_plan_three_tontines")]
    operations = [migrations.RunPython(raise_limit, lower_limit)]
