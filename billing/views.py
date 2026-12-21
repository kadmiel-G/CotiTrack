from datetime import timedelta

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import services
from .models import BillingSettings, Invoice, Payment, PaymentProvider, Subscription, SubscriptionPlan


def _errors(exc):
    return exc.messages if hasattr(exc, "messages") else [str(exc)]


def _public_plans():
    return SubscriptionPlan.objects.filter(is_public=True)


@login_required
def my_subscription(request):
    sub = services.refresh(request.user)
    plan = services.plan_in_force(sub)
    status_code, status_label = services.display_status(sub)
    returned = None
    reference = request.GET.get("paiement", "")
    if reference:
        returned = Payment.objects.filter(user=request.user, reference=reference).first()
    payments = Payment.objects.filter(user=request.user).select_related("plan", "invoice")[:20]
    return render(request, "billing/subscription.html", {
        "sub": sub, "plan": plan, "status_code": status_code, "status_label": status_label,
        "grace_end": sub.grace_end(), "in_grace": services.in_grace(sub),
        "usage": services.usage(request.user, plan), "payments": payments,
        "history": sub.history.select_related("from_plan", "to_plan", "actor")[:12],
        "returned": returned, "unavailable": reference == "indisponible", "provider_error": reference == "erreur",
    })


def plans(request):
    current = None
    if request.user.is_authenticated:
        current = services.effective_plan(request.user)
    provider = PaymentProvider.objects.filter(code="fedapay").first()
    plan_list = list(_public_plans())
    for previous, plan in zip([None] + plan_list, plan_list):
        plan.prev_name = previous.name if previous else ""
    return render(request, "billing/plans.html", {
        "plans": plan_list, "current": current, "provider": provider,
        "payments_available": services.payments_available(),
        "grace_days": BillingSettings.load().grace_days,
    })


@login_required
def choose(request, code):
    target = get_object_or_404(SubscriptionPlan, code=code.upper())
    try:
        q = services.quote(request.user, target)
    except ValidationError as exc:
        for message in _errors(exc):
            messages.error(request, message)
        return redirect("plans")
    if request.method == "POST":
        try:
            if q["action"] == "schedule":
                services.schedule_downgrade(request.user, target)
                messages.success(request, f"C'est noté : tu passeras en {target.name} à l'échéance.")
            elif q["action"] == "free":
                services.set_renewal(request.user, False)
                messages.success(request, "Ta formule s'arrêtera à l'échéance, puis tu passeras en Gratuit.")
            else:
                raise ValidationError("Rien à valider pour ce changement.")
        except ValidationError as exc:
            for message in _errors(exc):
                messages.error(request, message)
        return redirect("subscription")
    token = None
    available = services.payments_available()
    if q["action"] == "pay" and available:
        token = services.checkout_token(request.user, q)
    provider = PaymentProvider.objects.filter(code="fedapay").first()
    return render(request, "billing/choose.html", {
        "q": q, "target": target, "token": token, "payments_available": available,
        "checkout_url": f"{services.settings.PAYMENTS_API_URL}/api/billing/checkout", "provider": provider,
        "usage": services.usage(request.user, target),
        "period_days": BillingSettings.load().period_days,
    })


def _post_action(request, action, success):
    try:
        action()
        messages.success(request, success)
    except ValidationError as exc:
        for message in _errors(exc):
            messages.error(request, message)
    return redirect("subscription")


@login_required
@require_POST
def stop_renewal(request):
    return _post_action(request, lambda: services.set_renewal(request.user, False),
                        "Ta formule restera active jusqu'à l'échéance, puis tu passeras en Gratuit.")


@login_required
@require_POST
def resume_renewal(request):
    return _post_action(request, lambda: services.set_renewal(request.user, True),
                        "Ta formule continue : pense à la renouveler avant l'échéance.")


@login_required
@require_POST
def cancel_change(request):
    return _post_action(request, lambda: services.cancel_scheduled_change(request.user),
                        "Le changement de formule prévu est annulé.")


@login_required
def invoice(request, number):
    item = get_object_or_404(Invoice.objects.select_related("payment__provider", "user"), number=number)
    if item.user_id != request.user.id and not request.user.is_staff:
        raise Http404  # on ne révèle pas l'existence du justificatif
    return render(request, "billing/invoice.html", {"invoice": item})


# ---------------------------------------------------------------------------
# Espace administrateur
# ---------------------------------------------------------------------------

@staff_member_required
def staff_dashboard(request):
    now = timezone.now()
    subs = Subscription.objects.select_related("user", "plan")
    paid = subs.exclude(plan__code=services.FREE_CODE)
    succeeded = Payment.objects.filter(status=Payment.Status.SUCCEEDED)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total_users = subs.count()
    paying_users = Payment.objects.filter(status=Payment.Status.SUCCEEDED).values("user").distinct().count()
    query = request.GET.get("q", "").strip()
    listed = subs.order_by("-updated_at")
    if query:
        listed = listed.filter(Q(user__username__icontains=query) | Q(user__email__icontains=query))
    status_filter = request.GET.get("statut", "")
    if status_filter in Subscription.Status.values:
        listed = listed.filter(status=status_filter)
    return render(request, "billing/staff_dashboard.html", {
        "active_paid": paid.filter(status__in=[Subscription.Status.ACTIVE, Subscription.Status.CANCELLED]).count(),
        "expired": subs.filter(status=Subscription.Status.EXPIRED).count(),
        "suspended": subs.filter(status=Subscription.Status.SUSPENDED).count(),
        "revenue_month": succeeded.filter(confirmed_at__gte=month_start).aggregate(t=Sum("amount"))["t"] or 0,
        "revenue_total": succeeded.aggregate(t=Sum("amount"))["t"] or 0,
        "by_month": (succeeded.filter(confirmed_at__gte=now - timedelta(days=370))
                     .annotate(month=TruncMonth("confirmed_at")).values("month")
                     .annotate(total=Sum("amount"), count=Count("id")).order_by("-month")),
        "by_plan": (paid.values("plan__name").annotate(count=Count("id")).order_by("-count")),
        "failed": Payment.objects.filter(status__in=[Payment.Status.FAILED, Payment.Status.CANCELLED])
                         .select_related("user", "plan")[:15],
        "recent_payments": Payment.objects.select_related("user", "plan")[:15],
        "conversion": round(100 * paying_users / total_users, 1) if total_users else 0,
        "paying_users": paying_users, "total_users": total_users,
        "attempts": Payment.objects.count(),
        "success_rate": round(100 * succeeded.count() / Payment.objects.count(), 1) if Payment.objects.exists() else 0,
        "subscriptions": listed[:50], "query": query, "status_filter": status_filter,
        "statuses": Subscription.Status.choices,
        "provider": PaymentProvider.objects.filter(code="fedapay").first(),
        "payments_available": services.payments_available(),
    })


@staff_member_required
@require_POST
def staff_suspend(request, pk):
    sub = get_object_or_404(Subscription, pk=pk)
    try:
        services.suspend(sub, request.user, request.POST.get("reason", ""))
        messages.success(request, f"Abonnement de {sub.user} suspendu.")
    except ValidationError as exc:
        for message in _errors(exc):
            messages.error(request, message)
    return redirect("billing_admin")


@staff_member_required
@require_POST
def staff_unsuspend(request, pk):
    sub = get_object_or_404(Subscription, pk=pk)
    try:
        services.unsuspend(sub, request.user)
        messages.success(request, f"Suspension levée pour {sub.user}.")
    except ValidationError as exc:
        for message in _errors(exc):
            messages.error(request, message)
    return redirect("billing_admin")
