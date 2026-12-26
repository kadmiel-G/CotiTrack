"""Ce que l'accueil met en avant : ma prochaine cagnotte et mon prochain paiement.

Lecture seule. Complète services.dashboard_data, qui reste la source des listes.
"""

from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from accounts.names import has_phone_number

from . import services
from .business import business_tontines
from .models import Contribution, Participation, Round, Tontine

CARDS = 4
TRAIL = 5
FACES = 3


def _next_payout(user, today):
    """Le prochain tour où c'est moi qui reçois la cagnotte."""
    round_obj = (
        Round.objects.filter(
            beneficiary__user=user,
            beneficiary__status=Participation.Status.ACTIVE,
            status=Round.Status.OPEN,
            tontine__status=Tontine.Status.ACTIVE,
            due_date__gte=today,
        )
        .select_related("tontine", "beneficiary")
        .order_by("due_date", "pk")
        .first()
    )
    if round_obj:
        members = round_obj.members().count()
        round_obj.pot = (round_obj.tontine.contribution_amount or Decimal("0")) * members
        round_obj.days_left = (round_obj.due_date - today).days
        round_obj.trail = _trail(round_obj)
    return round_obj


def _trail(round_obj):
    """Le chemin vers ma cagnotte : quelques tours autour du mien."""
    rounds = list(round_obj.tontine.rounds.order_by("number"))
    mine = next(i for i, r in enumerate(rounds) if r.pk == round_obj.pk)
    start = max(0, min(mine - TRAIL // 2, len(rounds) - TRAIL))
    return rounds[start:start + TRAIL]


def _next_payment(user, today):
    """Le prochain tour à venir que je n'ai pas fini de payer (rien en attente)."""
    best = None
    participations = Participation.objects.filter(
        user=user, status=Participation.Status.ACTIVE, tontine__status=Tontine.Status.ACTIVE
    ).select_related("tontine")
    for participation in participations:
        due = participation.tontine.contribution_amount or Decimal("0")
        rounds = participation.owed_rounds().filter(
            status=Round.Status.OPEN, due_date__gt=today
        ).select_related("tontine", "beneficiary__user").order_by("due_date", "number")
        for round_obj in rounds:
            if best and round_obj.due_date >= best.due_date:
                break
            mine = round_obj.contributions.filter(participation=participation)
            if mine.filter(status=Contribution.Status.PENDING).exists():
                continue
            paid = mine.filter(status=Contribution.Status.CONFIRMED).aggregate(
                total=Sum("amount")
            )["total"] or Decimal("0")
            if paid < due:
                round_obj.my_remaining = due - paid
                best = round_obj
                break
    return best


def tontine_cards(tontines):
    """Une tontine en bref : tour en cours, montant collecté et trois visages."""
    cards = []
    for tontine in tontines:
        current = services.current_round(tontine)
        status = services.round_status(current) if current else None
        members = status["members"] if status else list(
            tontine.active_participations().select_related("user")
        )
        cards.append({
            "tontine": tontine, "round": current, "status": status,
            # Ceux qui cotisent à ce tour ; le groupe peut compter plus de monde.
            "members_count": len(members), "group_count": tontine.active_participations().count(),
            "paid_count": len(status["confirmed"]) if status else 0,
            "paid_percent": round(100 * len(status["confirmed"]) / len(members)) if status and members else 0,
            "missing_count": len(status["unpaid"]) + len(status["partial"]) if status else 0, "faces": [p.user for p in members[:FACES]],
        })
    return cards


def home_data(user):
    today = timezone.localdate()
    data = services.dashboard_data(user)
    urgent = data["my_late"] + data["my_today"]
    data["to_pay"] = urgent[0] if urgent else _next_payment(user, today)
    data["to_pay_late"] = bool(data["my_late"])
    data["to_pay_today"] = bool(data["my_today"]) and not data["my_late"]
    if data["to_pay_late"]:
        data["to_pay"].days_late = (today - data["to_pay"].due_date).days
    data["also_to_pay"] = urgent[1:]
    data["late_count"] = len(data["my_late"]) + sum(not d["pending"] for d in data["my_debts"])
    data["name_is_phone"] = has_phone_number(user.display_name)
    data["next_payout"] = _next_payout(user, today)

    data["cards"] = tontine_cards(data["tontines"][:CARDS])
    data["has_business"] = business_tontines(user).exists()
    return data
