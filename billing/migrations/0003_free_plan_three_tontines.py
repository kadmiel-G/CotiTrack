"""Formule Gratuit : 3 tontines en cours au lieu d'une.

Ne change la valeur que si elle est encore celle d'origine (1) : une limite
déjà réglée dans l'administration n'est jamais écrasée."""

from django.db import migrations


def raise_limit(apps, schema_editor):
    Plan = apps.get_model("billing", "SubscriptionPlan")
    Plan.objects.filter(code="FREE", max_active_tontines=1).update(max_active_tontines=3)


def lower_limit(apps, schema_editor):
    Plan = apps.get_model("billing", "SubscriptionPlan")
    Plan.objects.filter(code="FREE", max_active_tontines=3).update(max_active_tontines=1)


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_seed_plans")]
    operations = [migrations.RunPython(raise_limit, lower_limit)]
