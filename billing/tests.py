import base64
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from tontines import services as tontine_services
from tontines.models import Tontine

from . import services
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

SECRET = "x" * 40


def make_user(name, **extra):
    return User.objects.create_user(username=name, password="TestPassword123!", **extra)


def plan(code):
    return SubscriptionPlan.objects.get(code=code)


def new_tontine(user, name="T"):
    return tontine_services.create_tontine(
        user, name=name, contribution_amount=Decimal("1000"),
        frequency=Tontine.Frequency.MONTHLY, start_date=timezone.localdate(),
    )


def confirmed_payment(user, code, kind=Payment.Kind.NEW, amount=None, status=Payment.Status.SUCCEEDED):
    """Simule ce que fait l'API après vérification auprès du prestataire."""
    p = plan(code)
    return Payment.objects.create(
        reference=Payment.new_reference(), user=user, plan=p, kind=kind,
        amount=amount or p.price_monthly, provider=PaymentProvider.objects.get(code="fedapay"),
        provider_transaction_id=str(Payment.objects.count() + 1000), status=status,
        confirmed_at=timezone.now() if status == Payment.Status.SUCCEEDED else None,
    )


class SeedTests(TestCase):
    def test_four_plans_and_disabled_provider(self):
        self.assertEqual(list(SubscriptionPlan.objects.values_list("code", flat=True)),
                         ["FREE", "STANDARD", "PREMIUM", "PRO"])
        self.assertEqual(plan("STANDARD").price_monthly, 1500)
        self.assertEqual(plan("PRO").max_members_per_tontine, 300)
        self.assertIsNone(plan("PRO").max_active_tontines)
        self.assertEqual(plan("FREE").max_active_tontines, 3)
        self.assertFalse(PaymentProvider.objects.get(code="fedapay").is_enabled)


class LimitTests(TestCase):
    def setUp(self):
        self.org = make_user("org")

    def test_free_plan_allows_three_open_tontines(self):
        for name in ("Une", "Deux", "Trois"):
            new_tontine(self.org, name)
        with self.assertRaisesMessage(ValidationError, "formule Gratuit permet 3 tontines"):
            new_tontine(self.org, "Quatre")

    def test_finished_tontines_do_not_count(self):
        t = new_tontine(self.org)
        Tontine.objects.filter(pk=t.pk).update(status=Tontine.Status.COMPLETED)
        new_tontine(self.org, "Deuxième")

    def test_member_limit_uses_organizer_plan(self):
        p = plan("FREE")
        p.max_members_per_tontine = 3
        p.save()
        t = new_tontine(self.org)  # l'organisateur compte comme membre
        tontine_services.add_member(t, self.org, make_user("a"))
        tontine_services.add_member(t, self.org, make_user("b"))
        late = make_user("c")
        with self.assertRaisesMessage(ValidationError, "a atteint 3 membres"):
            tontine_services.join_by_code(late, t.invite_code)

    def test_paid_plan_raises_limits(self):
        for name in ("Une", "Deux", "Trois"):
            new_tontine(self.org, name)
        confirmed_payment(self.org, "STANDARD")
        new_tontine(self.org, "Quatre")
        self.assertEqual(services.effective_plan(self.org).code, "STANDARD")

    def test_limits_from_admin_are_applied_without_code_change(self):
        p = plan("FREE")
        p.max_active_tontines = 1
        p.save()
        new_tontine(self.org)
        with self.assertRaisesMessage(ValidationError, "formule Gratuit permet 1 tontine"):
            new_tontine(self.org, "Deuxième")


class ActivationTests(TestCase):
    def setUp(self):
        self.user = make_user("u")

    def test_pending_or_failed_payment_never_activates(self):
        confirmed_payment(self.user, "PREMIUM", status=Payment.Status.PENDING)
        self.assertEqual(services.effective_plan(self.user).code, "FREE")
        confirmed_payment(self.user, "PREMIUM", status=Payment.Status.FAILED)
        sub = services.refresh(self.user)
        self.assertEqual(sub.status, Subscription.Status.PAYMENT_FAILED)
        self.assertEqual(services.effective_plan(self.user).code, "FREE")
        self.assertEqual(Invoice.objects.count(), 0)

    def test_success_activates_once_with_invoice(self):
        pay = confirmed_payment(self.user, "PREMIUM")
        for _ in range(3):  # lectures répétées : un seul effet
            services.refresh(self.user)
        sub = Subscription.objects.get(user=self.user)
        self.assertEqual(sub.plan.code, "PREMIUM")
        self.assertEqual(sub.status, Subscription.Status.ACTIVE)
        self.assertEqual(Invoice.objects.filter(payment=pay).count(), 1)
        self.assertEqual(sub.history.filter(action=SubscriptionHistory.Action.ACTIVATED).count(), 1)
        days = (sub.current_period_end - sub.current_period_start).days
        self.assertEqual(days, BillingSettings.load().period_days)

    def test_renewal_extends_from_current_end(self):
        confirmed_payment(self.user, "STANDARD")
        end = services.refresh(self.user).current_period_end
        confirmed_payment(self.user, "STANDARD", kind=Payment.Kind.RENEW)
        sub = services.refresh(self.user)
        self.assertEqual(sub.current_period_end, end + timedelta(days=30))
        self.assertTrue(sub.history.filter(action=SubscriptionHistory.Action.RENEWED).exists())

    def test_grace_period_then_expiry_without_data_loss(self):
        confirmed_payment(self.user, "STANDARD")
        new_tontine(self.user, "A")
        new_tontine(self.user, "B")
        sub = services.refresh(self.user)
        end = sub.current_period_end
        grace = BillingSettings.load().grace_days
        in_grace = end + timedelta(days=grace - 1)
        self.assertEqual(services.effective_plan(self.user, in_grace).code, "STANDARD")
        self.assertTrue(services.in_grace(services.refresh(self.user, in_grace), in_grace))
        after = end + timedelta(days=grace + 1)
        self.assertEqual(services.effective_plan(self.user, after).code, "FREE")
        sub = Subscription.objects.get(user=self.user)
        self.assertEqual(sub.status, Subscription.Status.EXPIRED)
        self.assertEqual(Tontine.objects.filter(created_by=self.user).count(), 2)  # rien supprimé

    def test_stop_at_end_has_no_grace(self):
        confirmed_payment(self.user, "STANDARD")
        sub = services.set_renewal(self.user, False)
        self.assertEqual(sub.status, Subscription.Status.CANCELLED)
        after = sub.current_period_end + timedelta(hours=1)
        self.assertEqual(services.effective_plan(self.user, after).code, "FREE")

    def test_suspension_removes_paid_rights_and_is_logged(self):
        admin = make_user("admin", is_staff=True)
        confirmed_payment(self.user, "PREMIUM")
        sub = services.refresh(self.user)
        with self.assertRaises(ValidationError):
            services.suspend(sub, admin, "")
        services.suspend(sub, admin, "Fraude suspectée")
        self.assertEqual(services.effective_plan(self.user).code, "FREE")
        self.assertTrue(BillingAuditLog.objects.filter(action="SUBSCRIPTION_SUSPENDED", actor=admin).exists())
        services.unsuspend(sub, admin)
        self.assertEqual(services.effective_plan(self.user).code, "PREMIUM")


class QuoteTests(TestCase):
    def setUp(self):
        self.user = make_user("u")

    def test_new_subscription_costs_full_price(self):
        q = services.quote(self.user, plan("PREMIUM"))
        self.assertEqual((q["action"], q["kind"], q["amount"]), ("pay", "NEW", 3000))

    def test_upgrade_gets_prorated_credit(self):
        confirmed_payment(self.user, "STANDARD")
        q = services.quote(self.user, plan("PRO"))
        self.assertEqual(q["kind"], "UPGRADE")
        self.assertAlmostEqual(q["credit"], 1500, delta=2)
        self.assertEqual(q["amount"], 7500 - q["credit"])

    def test_downgrade_is_scheduled_without_payment(self):
        confirmed_payment(self.user, "PREMIUM")
        self.assertEqual(services.quote(self.user, plan("STANDARD"))["action"], "schedule")
        services.schedule_downgrade(self.user, plan("STANDARD"))
        sub = services.refresh(self.user)
        self.assertEqual(sub.plan.code, "PREMIUM")  # garde ce qu'il a payé
        self.assertEqual(sub.scheduled_plan.code, "STANDARD")
        self.assertEqual(services.quote(self.user, plan("PREMIUM"))["action"], "none")

    def test_hidden_plan_cannot_be_bought(self):
        p = plan("PRO")
        p.is_public = False
        p.save()
        with self.assertRaises(ValidationError):
            services.quote(self.user, p)


@override_settings(JWT_SECRET=SECRET, PAYMENTS_API_URL="https://api.example.test")
class CheckoutTokenTests(TestCase):
    def test_token_is_signed_and_fixes_amount(self):
        user = make_user("u")
        q = services.quote(user, plan("STANDARD"))
        token = services.checkout_token(user, q)
        header, body, sig = token.split(".")
        expected = hmac.new(SECRET.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
        self.assertEqual(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)), expected)
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        self.assertEqual(payload["purpose"], "checkout")
        self.assertEqual((payload["plan"], payload["amount"], payload["sub"]), ("STANDARD", 1500, str(user.pk)))
        self.assertLessEqual(payload["exp"] - payload["iat"], 600)

    def test_payment_closed_until_provider_enabled(self):
        self.assertFalse(services.payments_available())
        PaymentProvider.objects.filter(code="fedapay").update(is_enabled=True)
        self.assertTrue(services.payments_available())


class ViewTests(TestCase):
    def setUp(self):
        self.user = make_user("u")
        self.other = make_user("autre")

    def test_plans_page_is_public_and_lists_four_plans(self):
        resp = self.client.get(reverse("plans"))
        self.assertEqual(resp.status_code, 200)
        for name in ("Gratuit", "Standard", "Premium", "Professionnel"):
            self.assertContains(resp, name)
        self.assertContains(resp, "pas encore ouvert")

    def test_subscription_page_requires_login(self):
        self.assertEqual(self.client.get(reverse("subscription")).status_code, 302)
        self.client.force_login(self.user)
        resp = self.client.get(reverse("subscription"))
        self.assertContains(resp, "Formule Gratuit")

    def test_choose_without_payment_shows_unavailable_and_no_form(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("plan_choose", args=["premium"]))
        self.assertContains(resp, "Paiement bientôt disponible")
        self.assertNotContains(resp, 'name="token"')

    @override_settings(JWT_SECRET=SECRET, PAYMENTS_API_URL="https://api.example.test")
    def test_choose_with_payment_posts_to_api(self):
        PaymentProvider.objects.filter(code="fedapay").update(is_enabled=True)
        self.client.force_login(self.user)
        resp = self.client.get(reverse("plan_choose", args=["premium"]))
        self.assertContains(resp, 'action="https://api.example.test/api/billing/checkout"')
        self.assertContains(resp, 'name="token"')

    def test_invoice_visible_only_to_owner(self):
        confirmed_payment(self.user, "STANDARD")
        services.refresh(self.user)
        number = Invoice.objects.get().number
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("invoice", args=[number])).status_code, 404)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("invoice", args=[number])), "Total payé")

    def test_staff_dashboard_reserved_to_staff(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("billing_admin")).status_code, 302)
        self.client.force_login(make_user("chef", is_staff=True))
        self.assertContains(self.client.get(reverse("billing_admin")), "Revenus du mois")

    def test_limit_message_on_create_form(self):
        for name in ("Une", "Deux", "Trois"):
            new_tontine(self.user, name)
        self.client.force_login(self.user)
        resp = self.client.post(reverse("tontine_create"), {
            "name": "Deux", "contribution_amount": "1000", "currency": "XOF",
            "frequency": "MENSUELLE", "start_date": timezone.localdate().isoformat(),
        })
        self.assertContains(resp, "formule Gratuit permet 3 tontines")


class AdminAuditTests(TestCase):
    def test_plan_edit_is_logged_and_payments_read_only(self):
        admin = User.objects.create_superuser("root", "root@example.test", "TestPassword123!")
        self.client.force_login(admin)
        p = plan("STANDARD")
        url = reverse("admin:billing_subscriptionplan_change", args=[p.pk])
        resp = self.client.post(url, {
            "name": p.name, "tagline": p.tagline, "is_public": "on", "sort_order": p.sort_order,
            "price_monthly": 2000, "currency": "XOF", "max_members_per_tontine": 30,
            "max_active_tontines": 5, "features": p.features, "upcoming_features": p.upcoming_features,
            "annual_discount_percent": 0, "trial_days": 0,
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(plan("STANDARD").price_monthly, 2000)
        log = BillingAuditLog.objects.get(action="SUBSCRIPTIONPLAN_UPDATED")
        self.assertIn("price_monthly", log.message)
        self.assertEqual(self.client.get(reverse("admin:billing_payment_add")).status_code, 403)
