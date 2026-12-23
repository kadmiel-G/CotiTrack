"""Espace entreprise : les groupes « Au travail » d'un organisateur, réunis."""

from decimal import Decimal

from django.db.models import Q

from . import services
from .models import Participation, Tontine

FACES = 3


def business_tontines(user):
    """Groupes de travail en cours ou en préparation que cette personne gère ou collecte."""
    collected = Participation.objects.filter(
        user=user, role=Participation.Role.COLLECTOR, status=Participation.Status.ACTIVE
    ).values("tontine")
    return Tontine.objects.filter(
        Q(created_by=user) | Q(pk__in=collected),
        group_type=Tontine.GroupType.WORK,
        status__in=[Tontine.Status.DRAFT, Tontine.Status.ACTIVE, Tontine.Status.SUSPENDED],
    ).order_by("name")


def business_data(user):
    teams, totals = [], {}
    for tontine in business_tontines(user):
        round_obj = services.current_round(tontine)
        status = services.round_status(round_obj) if round_obj else None
        members = status["members"] if status else list(
            tontine.active_participations().select_related("user")
        )
        missing = len(status["unpaid"]) + len(status["partial"]) if status else 0
        teams.append({
            "tontine": tontine, "round": round_obj, "status": status, "missing": missing,
            "members_count": len(members), "faces": [p.user for p in members[:FACES]],
        })
        # Une devise ne s'additionne jamais avec une autre.
        if status and tontine.status == Tontine.Status.ACTIVE:
            total = totals.setdefault(tontine.currency, {
                "currency": tontine.currency, "collected": Decimal("0"), "expected": Decimal("0"),
                "missing": 0, "late": 0,
            })
            total["collected"] += status["collected"]
            total["expected"] += status["expected"]
            total["missing"] += missing
            total["late"] += bool(status["is_late"] and missing)
    # Les équipes à relancer d'abord : en retard, puis incomplètes.
    teams.sort(key=lambda t: (not (t["status"] and t["status"]["is_late"] and t["missing"]), -t["missing"]))
    return {"teams": teams, "totals": list(totals.values())}
