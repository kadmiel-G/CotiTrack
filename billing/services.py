"""
Logique des abonnements (source unique de vérité côté serveur).

Répartition des rôles :
- l'API NestJS parle au prestataire de paiement : elle crée le paiement,
  vérifie son statut auprès de FedaPay (retour et webhook signé) et le
  marque « réussi » ou « échoué » ;
- Django applique ici un paiement réussi à l'abonnement, une seule fois
  (verrou de ligne + applied_at), et calcule la formule en vigueur.

Aucune fonction de ce module ne marque un paiement comme réussi.
"""

import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    BillingAuditLog,
    BillingSettings,
    Invoice,
    Payment,
    PaymentProvider,
    Subscription,
    SubscriptionHistory,
    SubscriptionPlan,
)

FREE_CODE = "FREE"
MIN_PAYMENT = 100  # en dessous, les prestataires Mobile Money refusent souvent
CHECKOUT_TOKEN_TTL = 600


def free_plan():
    return SubscriptionPlan.objects.get(code=FREE_CODE)


def _history(sub, action, *, from_plan=None, to_plan=None, payment=None, actor=None, note=""):
    SubscriptionHistory.objects.create(
        subscription=sub, action=action, from_plan=from_plan, to_plan=to_plan,
        payment=payment, actor=actor, note=note[:255],
    )


def get_subscription(user):
    """Abonnement du compte, créé en Gratuit au premier accès."""
    sub = Subscription.objects.select_related("plan", "scheduled_plan").filter(user=user).first()
    if sub is None:
        sub, created = Subscription.objects.get_or_create(
            user=user, defaults={"plan": free_plan(), "status": Subscription.Status.ACTIVE}
        )
        if created:
            _history(sub, SubscriptionHistory.Action.CREATED, to_plan=sub.plan)
    return sub


# ---------------------------------------------------------------------------
# Formule en vigueur
# ---------------------------------------------------------------------------

def _rights_end(sub, grace_days):
    """Date jusqu'à laquelle la formule payante reste en vigueur."""
    if sub.plan.is_free or not sub.current_period_end:
        return None
    if sub.status == Subscription.Status.CANCELLED:
        return sub.current_period_end  # arrêt demandé : pas de période de grâce
    return sub.current_period_end + timedelta(days=grace_days)


def plan_in_force(sub, now=None, grace_days=None):
    """Formule dont le compte a réellement les droits, sans rien écrire."""
    now = now or timezone.now()
    if sub.status == Subscription.Status.SUSPENDED or sub.status == Subscription.Status.EXPIRED:
        return free_plan()
    if sub.plan.is_free:
        return sub.plan
    if grace_days is None:
        grace_days = BillingSettings.load().grace_days
    end = _rights_end(sub, grace_days)
    if end and now <= end:
        return sub.plan
    return free_plan()


def in_grace(sub, now=None):
    now = now or timezone.now()
    return (
        not sub.plan.is_free
        and sub.status not in (Subscription.Status.CANCELLED, Subscription.Status.SUSPENDED,
                               Subscription.Status.EXPIRED)
        and sub.current_period_end is not None
        and sub.current_period_end < now <= sub.grace_end()
    )


@transaction.atomic
def refresh(user, now=None):
    """Applique les paiements confirmés, puis fait expirer ce qui doit l'être.
    Appelé avant chaque lecture des droits : pas besoin de tâche planifiée."""
    now = now or timezone.now()
    get_subscription(user)
    sub = Subscription.objects.select_for_update().select_related("plan").get(user=user)
    _apply_confirmed_payments(sub, now)
    _record_failures(sub)
    if not sub.plan.is_free and sub.status != Subscription.Status.SUSPENDED:
        end = _rights_end(sub, BillingSettings.load().grace_days)
        if end is None or now > end:
            old = sub.plan
            sub.plan = free_plan()
            sub.status = Subscription.Status.EXPIRED
            sub.scheduled_plan = None
            sub.save(update_fields=["plan", "status", "scheduled_plan", "updated_at"])
            _history(sub, SubscriptionHistory.Action.EXPIRED, from_plan=old, to_plan=sub.plan,
                     note="Échéance dépassée : retour à la formule Gratuit. Aucune donnée supprimée.")
    return Subscription.objects.select_related("plan", "scheduled_plan").get(pk=sub.pk)


def effective_plan(user, now=None):
    """Point d'entrée des contrôles d'accès : la formule réellement en vigueur."""
    return plan_in_force(refresh(user, now), now)


def _apply_confirmed_payments(sub, now):
    period = timedelta(days=BillingSettings.load().period_days)
    pending = (Payment.objects.select_related("plan")
               .filter(user_id=sub.user_id, status=Payment.Status.SUCCEEDED, applied_at__isnull=True)
               .order_by("confirmed_at", "id"))
    for payment in pending:
        # Garde d'idempotence : un seul processus peut poser applied_at.
        if not Payment.objects.filter(pk=payment.pk, applied_at__isnull=True).update(applied_at=now):
            continue
        before = plan_in_force(sub, now)
        if payment.plan_id == sub.plan_id and before.pk == sub.plan_id and not sub.plan.is_free:
            start = max(now, sub.current_period_end or now)
            action = SubscriptionHistory.Action.RENEWED
            sub.current_period_end = start + period
        else:
            start = now
            if before.is_free:
                action = SubscriptionHistory.Action.ACTIVATED
            elif payment.plan.price_monthly > before.price_monthly:
                action = SubscriptionHistory.Action.UPGRADED
            else:
                action = SubscriptionHistory.Action.DOWNGRADED
            sub.plan = payment.plan
            sub.current_period_start = start
            sub.current_period_end = start + period
        if sub.status != Subscription.Status.SUSPENDED:
            sub.status = Subscription.Status.ACTIVE
        sub.auto_renew = True
        sub.scheduled_plan = None
        sub.save()
        Invoice.objects.create(
            number=f"FAC-{now:%Y}-{payment.pk:06d}", payment=payment, user_id=sub.user_id,
            plan_name=payment.plan.name, amount=payment.amount, currency=payment.currency,
            period_start=start, period_end=sub.current_period_end,
        )
        _history(sub, action, from_plan=before, to_plan=sub.plan, payment=payment,
                 note=f"Paiement {payment.reference} confirmé par {payment.provider.name}.")


def _record_failures(sub):
    failed = Payment.objects.filter(
        user_id=sub.user_id, status__in=[Payment.Status.FAILED, Payment.Status.CANCELLED]
    ).exclude(pk__in=SubscriptionHistory.objects.filter(
        subscription=sub, action=SubscriptionHistory.Action.PAYMENT_FAILED, payment__isnull=False
    ).values("payment_id"))
    for payment in failed:
        _history(sub, SubscriptionHistory.Action.PAYMENT_FAILED, to_plan=payment.plan, payment=payment,
                 note=payment.failure_reason or f"Paiement {payment.get_status_display().lower()}.")
        if sub.plan.is_free and sub.status in (Subscription.Status.ACTIVE, Subscription.Status.PENDING):
            sub.status = Subscription.Status.PAYMENT_FAILED
            sub.save(update_fields=["status", "updated_at"])


def display_status(sub, now=None):
    """Statut affiché, avec les cas qui ne sont pas stockés (attente, grâce)."""
    now = now or timezone.now()
    recent_pending = Payment.objects.filter(
        user_id=sub.user_id, status=Payment.Status.PENDING, created_at__gte=now - timedelta(hours=2)
    ).exists()
    if sub.status == Subscription.Status.SUSPENDED:
        return "SUSPENDED", "Suspendue"
    if recent_pending:
        return "PENDING", "Paiement en attente de confirmation"
    if in_grace(sub, now):
        return "GRACE", "Échéance dépassée : période de grâce"
    return sub.status, sub.get_status_display()


# ---------------------------------------------------------------------------
# Limites
# ---------------------------------------------------------------------------

def open_tontines(user):
    from tontines.models import Tontine
    return Tontine.objects.filter(created_by=user, status__in=[
        Tontine.Status.DRAFT, Tontine.Status.ACTIVE, Tontine.Status.SUSPENDED,
    ])


def usage(user, plan):
    tontines = list(open_tontines(user).order_by("-created_at"))
    rows = []
    for tontine in tontines:
        count = tontine.active_participations().count()
        rows.append({"tontine": tontine, "members": count, "limit": plan.max_members_per_tontine,
                     "percent": min(100, round(100 * count / plan.max_members_per_tontine))})
    limit = plan.max_active_tontines
    return {
        "open_count": len(tontines),
        "open_limit": limit,
        "open_percent": min(100, round(100 * len(tontines) / limit)) if limit else None,
        "tontines": rows,
    }


def check_can_create_tontine(user):
    plan = effective_plan(user)
    limit = plan.max_active_tontines
    if limit is not None and open_tontines(user).count() >= limit:
        raise ValidationError(
            f"Ta formule {plan.name} permet {limit} tontine{'s' if limit > 1 else ''} en cours. "
            "Termine ou archive une tontine, ou passe à une formule supérieure pour en créer une autre."
        )


def places_left(tontine):
    """Combien de personnes peuvent encore rejoindre, selon la formule de l'organisateur."""
    limit = effective_plan(tontine.created_by).max_members_per_tontine
    return max(0, limit - tontine.active_participations().count())


def check_can_add_member(tontine):
    plan = effective_plan(tontine.created_by)
    limit = plan.max_members_per_tontine
    if tontine.active_participations().count() >= limit:
        raise ValidationError(
            f"Cette tontine a atteint {limit} membres, la limite de la formule {plan.name} "
            "de son organisateur. L'organisateur peut passer à une formule supérieure."
        )


# ---------------------------------------------------------------------------
# Changement de formule
# ---------------------------------------------------------------------------

def quote(user, target, now=None):
    """Ce que coûte (ou ce que fait) le passage à la formule cible.
    Renvoie un dict : action = pay | schedule | free | none, avec le montant."""
    now = now or timezone.now()
    sub = refresh(user, now)
    current = plan_in_force(sub, now)
    if not target.is_public and target.pk != current.pk:
        raise ValidationError("Cette formule n'est pas proposée.")
    base = {"current": current, "target": target, "sub": sub, "amount": 0, "credit": 0, "kind": None}
    if target.is_free:
        if current.is_free:
            return {**base, "action": "none", "reason": "Tu es déjà en formule Gratuit."}
        return {**base, "action": "free"}
    if current.is_free:
        return {**base, "action": "pay", "kind": Payment.Kind.NEW, "amount": target.price_monthly}
    if target.pk == current.pk:
        if sub.scheduled_plan_id:
            return {**base, "action": "none",
                    "reason": "Un changement de formule est prévu à l'échéance : annule-le avant de renouveler."}
        return {**base, "action": "pay", "kind": Payment.Kind.RENEW, "amount": target.price_monthly}
    if target.price_monthly > current.price_monthly:
        period = timedelta(days=BillingSettings.load().period_days)
        remaining = max(timedelta(0), min(period, (sub.current_period_end or now) - now))
        credit = int(current.price_monthly * remaining / period)
        amount = max(target.price_monthly - credit, min(MIN_PAYMENT, target.price_monthly))
        return {**base, "action": "pay", "kind": Payment.Kind.UPGRADE, "amount": amount, "credit": credit}
    # Formule inférieure payante.
    if in_grace(sub, now):
        return {**base, "action": "pay", "kind": Payment.Kind.RENEW, "amount": target.price_monthly}
    return {**base, "action": "schedule"}


@transaction.atomic
def schedule_downgrade(user, target):
    q = quote(user, target)
    if q["action"] != "schedule":
        raise ValidationError("Ce changement ne peut pas être programmé.")
    sub = Subscription.objects.select_for_update().get(pk=q["sub"].pk)
    sub.scheduled_plan = target
    sub.save(update_fields=["scheduled_plan", "updated_at"])
    _history(sub, SubscriptionHistory.Action.DOWNGRADE_SCHEDULED, from_plan=q["current"], to_plan=target,
             actor=user, note="Appliqué au prochain renouvellement, après l'échéance.")
    return sub


@transaction.atomic
def cancel_scheduled_change(user):
    sub = Subscription.objects.select_for_update().get(pk=refresh(user).pk)
    if not sub.scheduled_plan_id:
        raise ValidationError("Aucun changement n'est prévu.")
    target = sub.scheduled_plan
    sub.scheduled_plan = None
    sub.save(update_fields=["scheduled_plan", "updated_at"])
    _history(sub, SubscriptionHistory.Action.DOWNGRADE_CANCELLED, to_plan=target, actor=user)
    return sub


@transaction.atomic
def set_renewal(user, enabled):
    """Arrêter à l'échéance (pas de période de grâce) ou reprendre."""
    sub = Subscription.objects.select_for_update().select_related("plan").get(pk=refresh(user).pk)
    if sub.plan.is_free:
        raise ValidationError("La formule Gratuit n'a pas d'échéance.")
    if enabled:
        if sub.status != Subscription.Status.CANCELLED:
            raise ValidationError("Le renouvellement est déjà actif.")
        sub.status, sub.auto_renew = Subscription.Status.ACTIVE, True
        action = SubscriptionHistory.Action.RENEWAL_RESUMED
    else:
        if sub.status not in (Subscription.Status.ACTIVE, Subscription.Status.PAYMENT_FAILED):
            raise ValidationError("Cette formule ne peut pas être arrêtée maintenant.")
        sub.status, sub.auto_renew, sub.scheduled_plan = Subscription.Status.CANCELLED, False, None
        action = SubscriptionHistory.Action.RENEWAL_CANCELLED
    sub.save(update_fields=["status", "auto_renew", "scheduled_plan", "updated_at"])
    _history(sub, action, actor=user)
    return sub


# ---------------------------------------------------------------------------
# Paiement : jeton signé remis à l'API
# ---------------------------------------------------------------------------

def payments_available():
    provider = PaymentProvider.objects.filter(code="fedapay").first()
    return bool(provider and provider.is_enabled and settings.PAYMENTS_API_URL and settings.JWT_SECRET)


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def checkout_token(user, q, now=None):
    """Jeton HS256 (10 min) signé avec le secret partagé de l'API : il fixe
    le compte, la formule, le type et le montant. L'API ne fait confiance
    à aucun montant venu du navigateur."""
    if q["action"] != "pay":
        raise ValidationError("Aucun paiement n'est nécessaire pour ce changement.")
    if not settings.JWT_SECRET or len(settings.JWT_SECRET) < 32:
        raise ValidationError("Le paiement n'est pas configuré.")
    issued = int(now.timestamp() if now else time.time())
    payload = {
        "sub": str(user.pk), "purpose": "checkout", "plan": q["target"].code, "kind": q["kind"],
        "amount": q["amount"], "currency": q["target"].currency, "jti": uuid.uuid4().hex,
        "iat": issued, "exp": issued + CHECKOUT_TOKEN_TTL,
    }
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(settings.JWT_SECRET.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{_b64(signature)}"


# ---------------------------------------------------------------------------
# Administration
# ---------------------------------------------------------------------------

def admin_log(actor, action, target, message):
    BillingAuditLog.objects.create(actor=actor, action=action, target=str(target)[:120], message=message[:255])


@transaction.atomic
def suspend(sub, actor, reason):
    if not actor.is_staff:
        raise PermissionDenied
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError("Indique le motif de la suspension (5 caractères minimum).")
    sub = Subscription.objects.select_for_update().get(pk=sub.pk)
    if sub.status == Subscription.Status.SUSPENDED:
        raise ValidationError("Cet abonnement est déjà suspendu.")
    sub.status, sub.suspended_reason = Subscription.Status.SUSPENDED, reason[:255]
    sub.save(update_fields=["status", "suspended_reason", "updated_at"])
    _history(sub, SubscriptionHistory.Action.SUSPENDED, actor=actor, note=reason)
    admin_log(actor, "SUBSCRIPTION_SUSPENDED", sub, f"Abonnement de {sub.user} suspendu : {reason}")
    return sub


@transaction.atomic
def unsuspend(sub, actor):
    if not actor.is_staff:
        raise PermissionDenied
    sub = Subscription.objects.select_for_update().get(pk=sub.pk)
    if sub.status != Subscription.Status.SUSPENDED:
        raise ValidationError("Cet abonnement n'est pas suspendu.")
    sub.status, sub.suspended_reason = Subscription.Status.ACTIVE, ""
    sub.save(update_fields=["status", "suspended_reason", "updated_at"])
    _history(sub, SubscriptionHistory.Action.UNSUSPENDED, actor=actor)
    admin_log(actor, "SUBSCRIPTION_UNSUSPENDED", sub, f"Suspension levée pour {sub.user}.")
    refresh(sub.user)
    return sub
