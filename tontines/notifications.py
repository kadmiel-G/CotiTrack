"""
Notifications affichées dans l'application (la cloche).

Rien n'est stocké : tout se déduit des échéances, des versements et du journal,
y compris de ce qui vient de l'API. Seule la date de dernière lecture est gardée
(User.notifications_seen_at). Un rappel redevient nouveau à chaque étape :
trois jours avant, le jour même, puis en retard.
"""

from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import AuditLog, Contribution, Participation, Round, Tontine
from .money import format_money

DAYS_BEFORE = 3
HISTORY_DAYS = 30
FIRST_VISIT_DAYS = 3
LIMIT = 40

GROUP_EVENTS = [
    AuditLog.Action.TONTINE_ACTIVATED, AuditLog.Action.TONTINE_SUSPENDED,
    AuditLog.Action.TONTINE_RESUMED, AuditLog.Action.TONTINE_COMPLETED,
    AuditLog.Action.ROUND_CLOSED, AuditLog.Action.POT_RECEIVED,
    # Un tour s'ajoute à la fin : tout le groupe est concerné.
    AuditLog.Action.MEMBER_JOINED_LATE,
]


def _midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def _item(kind, text, tontine, at, url, actor=None):
    return {"kind": kind, "text": text, "tontine": tontine.name, "at": at, "url": url, "actor": actor}


def _round_url(round_obj):
    return reverse("round_detail", args=[round_obj.pk])


def _reminders(user, today):
    mine = {
        p.tontine_id: p
        for p in Participation.objects.filter(
            user=user, status=Participation.Status.ACTIVE, tontine__status=Tontine.Status.ACTIVE
        )
    }
    rounds = list(
        Round.objects.filter(
            tontine__in=mine, status=Round.Status.OPEN, due_date__lte=today + timedelta(days=DAYS_BEFORE)
        ).select_related("tontine")
    )
    paid, waiting = defaultdict(Decimal), set()
    for c in Contribution.objects.filter(
        round__in=rounds, participation__in=mine.values(),
        status__in=[Contribution.Status.PENDING, Contribution.Status.CONFIRMED],
    ):
        if c.status == Contribution.Status.PENDING:
            waiting.add(c.round_id)
        else:
            paid[c.round_id] += c.amount

    items = []
    for r in rounds:
        me = mine[r.tontine_id]
        if r.beneficiary_id == me.pk and r.due_date >= today:
            when = "aujourd'hui" if r.due_date == today else f"le {r.due_date:%d/%m}"
            items.append(_item(
                "gold", f"C'est bientôt ton tour : tu reçois la cagnotte {when}.",
                r.tontine, _midnight(r.due_date - timedelta(days=DAYS_BEFORE)), _round_url(r),
            ))
        left = (r.tontine.contribution_amount or Decimal("0")) - paid[r.pk]
        owed = (me.first_round or 1) <= r.number and (me.last_round is None or r.number <= me.last_round)
        if not owed or r.pk in waiting or left <= 0:
            continue
        amount = format_money(left, r.tontine.currency)
        if r.due_date < today:
            kind, at = "late", r.due_date + timedelta(days=1)
            text = f"Ton paiement de {amount} est en retard depuis le {r.due_date:%d/%m}."
        elif r.due_date == today:
            kind, at, text = "due", today, f"Il te reste {amount} à payer aujourd'hui."
        else:
            kind, at = "due", r.due_date - timedelta(days=DAYS_BEFORE)
            text = f"Il te reste {amount} à payer avant le {r.due_date:%d/%m}."
        items.append(_item(kind, text, r.tontine, _midnight(at), _round_url(r)))
    for debt in services.my_closed_debts(user):
        r = debt["round"]
        if not debt["pending"]:
            amount = format_money(debt["remaining"], r.tontine.currency)
            items.append(_item(
                "late", f"Tu dois encore {amount} pour le tour {r.number}, déjà clôturé.",
                r.tontine, r.closed_at or _midnight(r.due_date), _round_url(r),
            ))
    return items


def _payments(user, since):
    items = []
    collected = Participation.objects.filter(
        user=user, role=Participation.Role.COLLECTOR, status=Participation.Status.ACTIVE
    ).values("tontine")
    # Une déclaration à confirmer reste affichée, même ancienne.
    for c in Contribution.objects.filter(
        Q(round__tontine__created_by=user) | Q(round__tontine__in=collected),
        status=Contribution.Status.PENDING, round__tontine__status__in=services.SETTLING_STATUSES,
    ).exclude(participation__user=user).select_related("round__tontine", "participation__user")[:LIMIT]:
        t = c.round.tontine
        items.append(_item(
            "review", f"{c.participation.user.display_name} dit avoir payé {format_money(c.amount, t.currency)}. À toi de confirmer.",
            t, c.recorded_at, _round_url(c.round), c.participation.user,
        ))
    for c in Contribution.objects.filter(
        participation__user=user, reviewed_at__gte=since,
        status__in=[Contribution.Status.CONFIRMED, Contribution.Status.REJECTED],
    ).exclude(reviewed_by=user).select_related("round__tontine", "reviewed_by")[:LIMIT]:
        t, amount = c.round.tontine, format_money(c.amount, c.round.tontine.currency)
        if c.status == Contribution.Status.CONFIRMED:
            kind, text = "paid", f"{c.reviewed_by.display_name} a confirmé ton paiement de {amount}."
        else:
            kind = "late"
            text = f"{c.reviewed_by.display_name} a rejeté ton paiement de {amount} : {c.rejection_reason}"
        items.append(_item(kind, text, t, c.reviewed_at, _round_url(c.round), c.reviewed_by))
    for r in Round.objects.filter(
        beneficiary__user=user, status=Round.Status.CLOSED, received_at__isnull=True, closed_at__isnull=False
    ).select_related("tontine")[:LIMIT]:
        items.append(_item(
            "gold", "Ta cagnotte est notée comme remise. Confirme que tu l'as reçue.",
            r.tontine, r.closed_at, _round_url(r),
        ))
    return items


def _activity(user, since):
    joined = dict(
        Participation.objects.filter(user=user, status=Participation.Status.ACTIVE).values_list("tontine", "joined_at")
    )
    logs = AuditLog.objects.filter(
        Q(action__in=GROUP_EVENTS, tontine__in=joined)
        | Q(action__in=[*GROUP_EVENTS, AuditLog.Action.MEMBER_JOINED], tontine__created_by=user),
        created_at__gte=since,
    ).exclude(actor=user).select_related("tontine", "actor")[:LIMIT]
    return [
        _item(
            # Les impayés des autres restent dans le journal.
            "group", log.message.split(" Impayés :")[0].split(" Incomplets :")[0], log.tontine,
            log.created_at, reverse("tontine_detail", args=[log.tontine_id]), log.actor,
        )
        for log in logs
        if log.tontine_id not in joined or log.created_at >= joined[log.tontine_id]
    ]


def for_user(user):
    """Les notifications de cette personne, de la plus récente à la plus ancienne."""
    now = timezone.now()
    since = now - timedelta(days=HISTORY_DAYS)
    items = []
    if user.notify_reminders:
        items += _reminders(user, timezone.localdate())
    if user.notify_payments:
        items += _payments(user, since)
    if user.notify_activity:
        items += _activity(user, since)
    seen = user.notifications_seen_at or now - timedelta(days=FIRST_VISIT_DAYS)
    for item in items:
        item["new"] = item["at"] > seen
    return sorted(items, key=lambda item: item["at"], reverse=True)[:LIMIT]


def unread_count(user):
    return sum(item["new"] for item in for_user(user))
