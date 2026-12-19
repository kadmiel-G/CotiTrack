"""Formules et prestataire de départ. Les limites (membres, tontines en cours)
sont affichées à partir des champs chiffrés ; les textes ne les répètent pas. Prix et limites se modifient ensuite
dans l'administration : cette migration ne les écrase jamais."""

from django.db import migrations

PLANS = [
    {
        "code": "FREE", "name": "Gratuit", "price_monthly": 0, "sort_order": 1,
        "tagline": "Pour lancer une première tontine en famille ou entre amis.",
        "max_members_per_tontine": 10, "max_active_tontines": 1,
        "features": "Suivi des cotisations et des tours\n"
                    "Confirmation des cotisations par le collecteur\nJournal d'audit complet, visible par tous les membres\n"
                    "Tableau de bord et alertes de retard",
        "upcoming_features": "Reçus numériques des cotisations\nNotifications par SMS ou WhatsApp",
    },
    {
        "code": "STANDARD", "name": "Standard", "price_monthly": 1500, "sort_order": 2,
        "tagline": "Pour les groupes qui gèrent plusieurs tontines.",
        "max_members_per_tontine": 30, "max_active_tontines": 5,
        "features": "Tout ce que contient Gratuit",
        "upcoming_features": "Rapports mensuels\nExport PDF des rapports\nNotifications avancées",
    },
    {
        "code": "PREMIUM", "name": "Premium", "price_monthly": 3000, "sort_order": 3,
        "tagline": "Pour les grandes tontines et les associations.",
        "max_members_per_tontine": 100, "max_active_tontines": 20,
        "features": "Tout ce que contient Standard",
        "upcoming_features": "Rapports financiers avancés\nExport PDF et Excel\nDouble validation des opérations\n"
                             "Vérificateurs indépendants\nAssistance prioritaire",
    },
    {
        "code": "PRO", "name": "Professionnel", "price_monthly": 7500, "sort_order": 4,
        "tagline": "Pour les collecteurs et structures qui gèrent de nombreux groupes.",
        "max_members_per_tontine": 300, "max_active_tontines": None,
        "features": "Tout ce que contient Premium",
        "upcoming_features": "Tableau de bord professionnel et rapports consolidés\nGestion multi-collecteurs et permissions\n"
                             "Outils de supervision\nAssistance prioritaire renforcée",
    },
]


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "SubscriptionPlan")
    Provider = apps.get_model("billing", "PaymentProvider")
    Settings = apps.get_model("billing", "BillingSettings")
    for data in PLANS:
        code = data.pop("code")
        Plan.objects.get_or_create(code=code, defaults=data)
        data["code"] = code
    Provider.objects.get_or_create(code="fedapay", defaults={
        "name": "FedaPay", "is_enabled": False, "environment": "sandbox",
        "methods": "MTN Mobile Money, Moov Money, Visa, Mastercard", "countries": "BJ",
    })
    Settings.objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_subscriptions")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
