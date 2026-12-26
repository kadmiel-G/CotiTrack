import re
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import unquote, urlencode

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts import faces
from accounts.models import User

from . import notifications, services
from .business import business_data
from .forms import TontineForm
from .home import home_data
from .models import AuditLog, Contribution, Participation, Round, Tontine, add_months


def make_user(username, role=User.Role.MEMBER):
    return User.objects.create_user(username=username, password="TestPassword123!", role=role)


class Fixture(TestCase):
    def setUp(self):
        self.org = make_user("awa")
        self.bob = make_user("bob")
        self.carla = make_user("carla")
        self.outsider = make_user("intrus")
        self.tontine = services.create_tontine(
            self.org,
            name="Tontine du marché",
            contribution_amount=Decimal("10000"),
            frequency=Tontine.Frequency.MONTHLY,
            start_date=timezone.localdate() - timedelta(days=5),
        )

    def launch(self):
        services.add_member(self.tontine, self.bob, self.bob)
        services.add_member(self.tontine, self.org, self.carla)
        services.activate_tontine(self.tontine, self.org)
        # Pas de refresh_from_db : l'objet en mémoire doit déjà être à jour.
        self.assertEqual(self.tontine.status, Tontine.Status.ACTIVE)
        return self.tontine.rounds.get(number=1)

    def pay_confirmed(self, round_obj, user, amount=None):
        """Un versement reçu : le sien passe d'abord par « en attente »."""
        c = services.record_contribution(
            round_obj, self.org, self.part(user), amount=amount,
            method="ESPECES", paid_on=timezone.localdate(),
        )
        if c.status == Contribution.Status.PENDING:
            c = services.review_contribution(c, self.org, approve=True)
        return c

    def part(self, user):
        return self.tontine.participations.get(user=user)


class DateTests(TestCase):
    def test_add_months_clamps_end_of_month(self):
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 15), 3), date(2027, 2, 15))

    def test_custom_frequency(self):
        t = Tontine(start_date=date(2026, 1, 1), frequency=Tontine.Frequency.CUSTOM, interval_days=10)
        self.assertEqual(t.due_date_for(2), date(2026, 1, 21))


class TontineLifecycleTests(Fixture):
    def test_creator_is_collector_member_and_logged(self):
        p = self.part(self.org)
        self.assertEqual(p.role, Participation.Role.COLLECTOR)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.TONTINE_CREATED).exists())
        self.assertEqual(len(self.tontine.invite_code), 8)

    def test_join_by_code_case_insensitive(self):
        services.join_by_code(self.bob, self.tontine.invite_code.lower())
        self.assertEqual(self.tontine.active_participations().count(), 2)

    def test_cannot_join_twice(self):
        services.join_by_code(self.bob, self.tontine.invite_code)
        with self.assertRaises(ValidationError):
            services.join_by_code(self.bob, self.tontine.invite_code)

    def test_unknown_code(self):
        with self.assertRaises(ValidationError):
            services.join_by_code(self.bob, "NOPE1234")

    def test_activation_requires_two_members(self):
        with self.assertRaises(ValidationError):
            services.activate_tontine(self.tontine, self.org)

    def test_only_organizer_activates(self):
        services.add_member(self.tontine, self.bob, self.bob)
        with self.assertRaises(PermissionDenied):
            services.activate_tontine(self.tontine, self.bob)

    def test_activation_generates_rounds_in_order(self):
        services.add_member(self.tontine, self.bob, self.bob)
        services.add_member(self.tontine, self.carla, self.carla)
        ids = [self.part(u).pk for u in (self.carla, self.org, self.bob)]
        services.set_order(self.tontine, self.org, ids)
        services.activate_tontine(self.tontine, self.org)

        rounds = list(self.tontine.rounds.order_by("number"))
        self.assertEqual([r.beneficiary.user for r in rounds], [self.carla, self.org, self.bob])
        start = self.tontine.start_date
        self.assertEqual([r.due_date for r in rounds], [add_months(start, i) for i in range(3)])
        self.tontine.refresh_from_db()
        self.assertEqual(self.tontine.status, Tontine.Status.ACTIVE)

    def test_cannot_join_once_finished(self):
        self.launch()
        Tontine.objects.filter(pk=self.tontine.pk).update(status=Tontine.Status.COMPLETED)
        with self.assertRaisesMessage(ValidationError, "elle est terminée"):
            services.join_by_code(self.outsider, self.tontine.invite_code)

    def test_locked_fields_after_launch(self):
        self.launch()
        with self.assertRaises(ValidationError):
            services.update_tontine(self.tontine, self.org, {"contribution_amount"})

    def test_remove_member_in_draft(self):
        services.add_member(self.tontine, self.bob, self.bob)
        services.remove_member(self.tontine, self.org, self.part(self.bob))
        self.assertEqual(self.part(self.bob).status, Participation.Status.LEFT)
        with self.assertRaises(ValidationError):
            services.remove_member(self.tontine, self.org, self.part(self.org))

    def test_suspend_and_resume(self):
        self.launch()
        services.set_suspended(self.tontine, self.org, True)
        self.assertEqual(self.tontine.status, Tontine.Status.SUSPENDED)
        services.set_suspended(self.tontine, self.org, False)
        self.assertEqual(self.tontine.status, Tontine.Status.ACTIVE)


class ContributionTests(Fixture):
    def test_member_declares_pending_then_collector_confirms(self):
        r1 = self.launch()
        c = services.record_contribution(
            r1, self.bob, self.part(self.bob),
            method=Contribution.Method.MOBILE_MONEY, paid_on=timezone.localdate(),
        )
        self.assertEqual(c.status, Contribution.Status.PENDING)
        self.assertEqual(c.amount, Decimal("10000"))
        services.review_contribution(c, self.org, approve=True)
        c.refresh_from_db()
        self.assertEqual(c.status, Contribution.Status.CONFIRMED)
        self.assertEqual(c.reviewed_by, self.org)

    def test_collector_records_for_member_confirmed_directly(self):
        r1 = self.launch()
        c = services.record_contribution(
            r1, self.org, self.part(self.carla),
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )
        self.assertEqual(c.status, Contribution.Status.CONFIRMED)
        self.assertEqual(c.recorded_by, self.org)

    def test_member_cannot_record_for_someone_else(self):
        r1 = self.launch()
        with self.assertRaises(PermissionDenied):
            services.record_contribution(
                r1, self.bob, self.part(self.carla),
                method=Contribution.Method.CASH, paid_on=timezone.localdate(),
            )

    def test_member_cannot_review(self):
        r1 = self.launch()
        c = services.record_contribution(
            r1, self.carla, self.part(self.carla),
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )
        with self.assertRaises(PermissionDenied):
            services.review_contribution(c, self.bob, approve=True)

    def test_collector_cannot_confirm_own_contribution(self):
        r1 = self.launch()
        services.set_member_role(self.tontine, self.org, self.part(self.bob), Participation.Role.COLLECTOR)
        c = services.record_contribution(
            r1, self.bob, self.part(self.bob),
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )
        self.assertEqual(c.status, Contribution.Status.PENDING)
        with self.assertRaises(ValidationError):
            services.review_contribution(c, self.bob, approve=True)

    def test_no_duplicate_but_rejected_can_be_redone(self):
        r1 = self.launch()
        kwargs = dict(method=Contribution.Method.CASH, paid_on=timezone.localdate())
        c = services.record_contribution(r1, self.bob, self.part(self.bob), **kwargs)
        with self.assertRaises(ValidationError):
            services.record_contribution(r1, self.bob, self.part(self.bob), **kwargs)
        with self.assertRaises(ValidationError):
            services.review_contribution(c, self.org, approve=False)  # motif obligatoire
        services.review_contribution(c, self.org, approve=False, reason="Aucun paiement reçu")
        again = services.record_contribution(r1, self.bob, self.part(self.bob), **kwargs)
        self.assertEqual(again.status, Contribution.Status.PENDING)

    def test_future_date_refused(self):
        r1 = self.launch()
        with self.assertRaises(ValidationError):
            services.record_contribution(
                r1, self.bob, self.part(self.bob),
                method=Contribution.Method.CASH, paid_on=timezone.localdate() + timedelta(days=1),
            )

    def test_round_status_and_close(self):
        r1 = self.launch()
        today = timezone.localdate()
        self.pay_confirmed(r1, self.org)
        services.record_contribution(r1, self.org, self.part(self.bob), method="ESPECES", paid_on=today)
        status = services.round_status(r1)
        self.assertEqual(status["collected"], Decimal("20000"))
        self.assertEqual(status["expected"], Decimal("30000"))
        self.assertEqual(status["unpaid"], [self.part(self.carla)])

        pending = services.record_contribution(r1, self.carla, self.part(self.carla), method="ESPECES", paid_on=today)
        with self.assertRaises(ValidationError):
            services.close_round(r1, self.org)  # une cotisation attend une confirmation
        services.review_contribution(pending, self.org, approve=True)
        services.close_round(r1, self.org)
        r1.refresh_from_db()
        self.assertEqual(r1.status, Round.Status.CLOSED)
        log = AuditLog.objects.filter(action=AuditLog.Action.ROUND_CLOSED).get()
        self.assertIn("30\u202f000 FCFA", log.message)
        with self.assertRaises(ValidationError):
            services.record_contribution(r1, self.org, self.part(self.org), method="ESPECES", paid_on=today)

    def test_closing_last_round_completes_tontine(self):
        self.launch()
        for r in self.tontine.rounds.order_by("number"):
            services.close_round(r, self.org)
        self.tontine.refresh_from_db()
        self.assertEqual(self.tontine.status, Tontine.Status.COMPLETED)

    def test_dashboard_lists_late_and_to_review(self):
        r1 = self.launch()  # échéance du tour 1 passée de 5 jours
        services.record_contribution(r1, self.carla, self.part(self.carla), method="ESPECES",
                                     paid_on=timezone.localdate())
        bob = services.dashboard_data(self.bob)
        self.assertEqual(bob["my_late"], [r1])
        self.assertEqual(bob["to_review_count"], 0)
        org = services.dashboard_data(self.org)
        self.assertEqual(org["to_review_count"], 1)
        carla = services.dashboard_data(self.carla)
        self.assertEqual(carla["my_late"], [])
        # Un simple membre voit bien le nombre total de membres.
        self.assertEqual(bob["tontines"][0].members_count, 3)


class AccessTests(Fixture):
    def test_visibility(self):
        services.add_member(self.tontine, self.bob, self.bob)
        self.assertTrue(services.can_view(self.tontine, self.bob))
        self.assertFalse(services.can_view(self.tontine, self.outsider))
        auditor = make_user("audit", User.Role.AUDITOR)
        self.assertTrue(services.can_view(self.tontine, auditor))
        self.assertFalse(services.can_collect(self.tontine, auditor))
        self.assertEqual(list(services.visible_tontines(self.outsider)), [])


class ViewTests(Fixture):
    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp["Location"])

    def test_outsider_gets_404_on_tontine(self):
        self.client.force_login(self.outsider)
        resp = self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_full_flow_through_views(self):
        self.client.force_login(self.org)
        resp = self.client.post(reverse("tontine_create"), {
            "name": "Tontine des amies", "description": "", "contribution_amount": "5000",
            "currency": "xof", "frequency": "HEBDOMADAIRE", "start_date": timezone.localdate().isoformat(),
        })
        tontine = Tontine.objects.get(name="Tontine des amies")
        self.assertRedirects(resp, reverse("tontine_detail", args=[tontine.pk]))
        self.assertEqual(tontine.currency, "XOF")

        self.client.force_login(self.bob)
        resp = self.client.post(reverse("tontine_join"), {"code": tontine.invite_code})
        self.assertRedirects(resp, reverse("tontine_detail", args=[tontine.pk]))

        self.client.force_login(self.org)
        resp = self.client.post(reverse("tontine_activate", args=[tontine.pk]))
        self.assertRedirects(resp, reverse("tontine_detail", args=[tontine.pk]))
        round1 = tontine.rounds.get(number=1)

        self.client.force_login(self.bob)
        bob_part = tontine.participations.get(user=self.bob)
        resp = self.client.post(reverse("contribution_add", args=[round1.pk]), {
            "participation": bob_part.pk, "amount": "5000", "method": "MOBILE_MONEY",
            "paid_on": timezone.localdate().isoformat(), "reference": "MM123",
        })
        self.assertRedirects(resp, reverse("round_detail", args=[round1.pk]) + "#top")
        contribution = Contribution.objects.get(participation=bob_part)
        self.assertEqual(contribution.status, Contribution.Status.PENDING)

        self.client.force_login(self.org)
        resp = self.client.post(reverse("contribution_confirm", args=[contribution.pk]))
        self.assertRedirects(resp, reverse("round_detail", args=[round1.pk]))
        contribution.refresh_from_db()
        self.assertEqual(contribution.status, Contribution.Status.CONFIRMED)

        for name in ("dashboard", "tontine_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        for name in ("tontine_detail", "tontine_audit", "tontine_edit"):
            self.assertEqual(self.client.get(reverse(name, args=[tontine.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("round_detail", args=[round1.pk])).status_code, 200)

    def test_member_cannot_activate_via_view(self):
        services.add_member(self.tontine, self.bob, self.bob)
        self.client.force_login(self.bob)
        resp = self.client.post(reverse("tontine_activate", args=[self.tontine.pk]))
        self.assertEqual(resp.status_code, 403)

    def test_get_on_action_not_allowed(self):
        self.client.force_login(self.org)
        resp = self.client.get(reverse("tontine_activate", args=[self.tontine.pk]))
        self.assertEqual(resp.status_code, 405)


class PartialPaymentTests(Fixture):
    def pay(self, round_obj, actor, member, amount=None):
        return services.record_contribution(
            round_obj, actor, self.part(member), amount=amount,
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )

    def row(self, round_obj, member):
        return next(r for r in services.round_status(round_obj)["rows"] if r["participation"].user == member)

    def test_partial_is_not_paid_until_total_reached(self):
        r1 = self.launch()
        self.pay(r1, self.org, self.bob, "1000")
        row = self.row(r1, self.bob)
        self.assertEqual((row["state"], row["remaining"]), ("partial", Decimal("9000")))
        self.assertEqual(services.dashboard_data(self.bob)["my_late"][0].my_remaining, Decimal("9000"))
        second = self.pay(r1, self.org, self.bob)  # sans montant : le reste dû
        self.assertEqual(second.amount, Decimal("9000"))
        self.assertEqual(self.row(r1, self.bob)["state"], "paid")
        self.assertEqual(services.dashboard_data(self.bob)["my_late"], [])

    def test_cannot_exceed_what_is_due(self):
        r1 = self.launch()
        with self.assertRaisesMessage(ValidationError, "tour suivant"):
            self.pay(r1, self.bob, self.bob, "20000")
        self.pay(r1, self.org, self.bob)
        with self.assertRaisesMessage(ValidationError, "déjà tout payé"):
            self.pay(r1, self.org, self.bob, "1")

    def test_close_logs_incomplete_payments(self):
        r1 = self.launch()
        self.pay(r1, self.org, self.bob, "1000")
        services.close_round(r1, self.org)
        message = AuditLog.objects.get(action=AuditLog.Action.ROUND_CLOSED).message
        self.assertIn("Incomplets : bob (reste 9\u202f000 FCFA)", message)

    def test_member_cancels_own_pending_only(self):
        r1 = self.launch()
        c = self.pay(r1, self.bob, self.bob, "100")
        with self.assertRaises(PermissionDenied):
            services.cancel_contribution(c, self.carla)
        services.cancel_contribution(c, self.bob)
        again = self.pay(r1, self.bob, self.bob)
        services.review_contribution(again, self.org, approve=True)
        with self.assertRaises(PermissionDenied):
            services.cancel_contribution(again, self.bob, "erreur")

    def test_organizer_corrects_confirmed_with_reason_while_open(self):
        r1 = self.launch()
        c = self.pay(r1, self.org, self.bob)
        with self.assertRaises(ValidationError):
            services.cancel_contribution(c, self.org)
        services.cancel_contribution(c, self.org, "Mauvaise personne")
        self.assertEqual(self.row(r1, self.bob)["state"], "unpaid")
        self.assertTrue(AuditLog.objects.filter(message__contains="Mauvaise personne").exists())
        c = self.pay(r1, self.org, self.bob)
        services.close_round(r1, self.org)
        with self.assertRaises(ValidationError):
            services.cancel_contribution(c, self.org, "Trop tard")

    def test_other_collector_cannot_correct_confirmed(self):
        r1 = self.launch()
        services.set_member_role(self.tontine, self.org, self.part(self.bob), Participation.Role.COLLECTOR)
        c = self.pay(r1, self.org, self.carla)
        with self.assertRaises(PermissionDenied):
            services.cancel_contribution(c, self.bob, "motif")

    def test_rounds_close_in_order(self):
        self.launch()
        with self.assertRaisesMessage(ValidationError, "Clôture d'abord le tour 1"):
            services.close_round(self.tontine.rounds.get(number=2), self.org)

    def test_only_beneficiary_confirms_receipt_once(self):
        r1 = self.launch()
        with self.assertRaises(ValidationError):
            services.confirm_receipt(r1, self.org)  # tour encore ouvert
        services.close_round(r1, self.org)
        self.assertEqual(services.dashboard_data(self.org)["to_acknowledge"], [r1])
        with self.assertRaises(PermissionDenied):
            services.confirm_receipt(r1, self.bob)
        services.confirm_receipt(r1, self.org)
        with self.assertRaises(ValidationError):
            services.confirm_receipt(r1, self.org)
        self.assertEqual(services.dashboard_data(self.org)["to_acknowledge"], [])

    def test_rejection_is_shown_until_redone(self):
        r1 = self.launch()
        c = self.pay(r1, self.bob, self.bob)
        services.review_contribution(c, self.org, approve=False, reason="Rien reçu")
        self.client.force_login(self.bob)
        self.assertContains(self.client.get(reverse("dashboard")), "Rien reçu")
        self.pay(r1, self.bob, self.bob)
        self.assertEqual(services.dashboard_data(self.bob)["my_rejected"], [])

    def test_due_today_is_not_late(self):
        self.tontine.start_date = timezone.localdate()
        self.tontine.save()
        r1 = self.launch()
        data = services.dashboard_data(self.bob)
        self.assertEqual((data["my_late"], data["my_today"]), ([], [r1]))

    def test_round_page_actions_by_role(self):
        r1 = self.launch()
        c = self.pay(r1, self.bob, self.bob, "1000")
        url = reverse("round_detail", args=[r1.pk])
        cancel = reverse("contribution_cancel", args=[c.pk])
        self.client.force_login(self.carla)
        self.assertNotContains(self.client.get(url), cancel)
        self.assertEqual(self.client.post(cancel).status_code, 403)
        self.client.force_login(self.bob)
        self.assertContains(self.client.get(url), "Annuler ma déclaration")
        self.client.force_login(self.org)
        page = self.client.get(url)
        self.assertContains(page, "Choisis un membre")
        self.assertNotContains(page, "Annuler ma déclaration")
        self.client.post(reverse("contribution_confirm", args=[c.pk]))
        self.assertContains(self.client.get(url), "Partiel, reste 9\u202f000 FCFA")

    def test_collector_must_choose_a_member(self):
        r1 = self.launch()
        self.client.force_login(self.org)
        resp = self.client.post(reverse("contribution_add", args=[r1.pk]), {
            "participation": "", "amount": "10000", "method": "ESPECES",
            "paid_on": timezone.localdate().isoformat(),
        }, follow=True)
        self.assertContains(resp, "Choisis le membre concerné.")
        self.assertFalse(Contribution.objects.exists())


class ClosedRoundDebtTests(Fixture):
    """Ce qui manque à la clôture reste dû, visible et payable."""

    def setUp(self):
        super().setUp()
        self.r1 = self.launch()
        self.beneficiary = self.r1.beneficiary.user
        self.debtor, self.partial = [u for u in (self.org, self.bob, self.carla) if u != self.beneficiary]
        self.pay(self.partial, "4000")
        self.r1 = services.close_round(self.r1, self.org)

    def pay(self, user, amount=None):
        return self.pay_confirmed(self.r1, user, amount)

    def debts(self):
        self.tontine.refresh_from_db()
        return {d["participation"].user: d["remaining"] for d in services.closed_round_debts(self.tontine)}

    def test_debts_stay_after_closing_except_for_the_beneficiary(self):
        self.assertEqual(self.debts(), {self.debtor: Decimal("10000"), self.partial: Decimal("6000")})
        self.assertEqual(services.my_closed_debts(self.beneficiary), [])
        self.assertEqual(services.my_closed_debts(self.outsider), [])

    def test_debtor_sees_it_and_pays_late(self):
        self.client.force_login(self.partial)
        home = self.client.get("/tableau-de-bord/")
        self.assertContains(home, "Tu dois encore")
        self.assertContains(home, f"Cet argent revient à {self.beneficiary.display_name}")
        self.assertTrue(any("Tu dois encore" in i["text"] for i in notifications.for_user(self.partial)))
        self.assertContains(self.client.get(f"/tours/{self.r1.pk}/"), 'id="declarer"')
        self.client.post(f"/tours/{self.r1.pk}/cotisations/ajouter/", {
            "participation": self.part(self.partial).pk, "amount": "6000", "method": "ESPECES",
            "paid_on": timezone.localdate().isoformat(),
        })
        late = self.r1.contributions.get(status=Contribution.Status.PENDING)
        services.review_contribution(late, self.org, approve=True)
        self.assertEqual(self.debts(), {self.debtor: Decimal("10000")})
        self.assertIn("en retard", " ".join(self.tontine.audit_logs.values_list("message", flat=True)))

    def test_pot_received_does_not_grow_with_late_payments(self):
        self.pay(self.debtor)
        status = services.round_status(self.r1)
        self.assertEqual((status["handed"], status["collected"]), (Decimal("4000"), Decimal("14000")))

    def test_only_late_payments_can_be_corrected(self):
        before = self.r1.contributions.get()
        late = self.pay(self.debtor)
        with self.assertRaisesMessage(ValidationError, "compté à la clôture"):
            services.cancel_contribution(before, self.org, "erreur")
        services.cancel_contribution(late, self.org, "erreur")
        self.assertEqual(self.debts()[self.debtor], Decimal("10000"))

    def test_beneficiary_owes_nothing_once_closed(self):
        with self.assertRaisesMessage(ValidationError, "il ne doit rien"):
            self.pay(self.beneficiary)

    def test_still_payable_when_the_tontine_is_over(self):
        for r in self.tontine.rounds.filter(status=Round.Status.OPEN).order_by("number"):
            services.close_round(r, self.org)
        self.tontine.refresh_from_db()
        self.assertEqual(self.tontine.status, Tontine.Status.COMPLETED)
        self.r1.refresh_from_db()
        self.pay(self.debtor)
        self.assertNotIn(1, [d["round"].number for d in services.my_closed_debts(self.debtor)])
        self.client.force_login(self.org)
        self.assertContains(self.client.get(f"/tontines/{self.tontine.pk}/"), "Retards à récupérer")

    def test_suspended_tontine_takes_no_late_payment(self):
        Tontine.objects.filter(pk=self.tontine.pk).update(status=Tontine.Status.SUSPENDED)
        self.r1 = Round.objects.get(pk=self.r1.pk)
        with self.assertRaisesMessage(ValidationError, "pas active"):
            self.pay(self.debtor)

    def test_members_do_not_see_the_debts_of_others(self):
        member = next(u for u in (self.bob, self.carla) if u != self.beneficiary)
        self.client.force_login(self.beneficiary if self.beneficiary != self.org else member)
        page = self.client.get(f"/tontines/{self.tontine.pk}/")
        self.assertNotContains(page, "Retards à récupérer")


class JournalNameTests(Fixture):
    def test_journal_uses_the_name_people_see(self):
        self.bob.first_name = "Maman Rachidath"
        self.bob.save()
        services.add_member(self.tontine, self.bob, self.bob)
        self.assertEqual(self.tontine.audit_logs.first().message, "Maman Rachidath a rejoint la tontine.")

    def test_guest_name_cannot_be_a_phone_number(self):
        with self.assertRaisesMessage(ValidationError, "verrait ce numéro"):
            services.add_guest(self.tontine, self.org, "01 97 45 12 30")


class GroupTests(Fixture):
    def test_guest_without_account(self):
        p = services.add_guest(self.tontine, self.org, "  Maman   Léontine ")
        self.assertEqual((p.user.display_name, p.user.username), ("Maman Léontine", "Maman_Léontine"))
        self.assertTrue(p.user.is_guest)
        self.assertEqual(services.add_guest(self.tontine, self.org, "Maman Léontine").user.username, "Maman_Léontine_2")
        services.activate_tontine(self.tontine, self.org)
        c = services.record_contribution(self.tontine.rounds.get(number=1), self.org, p,
                                         method="ESPECES", paid_on=timezone.localdate())
        self.assertEqual(c.status, Contribution.Status.CONFIRMED)

    def test_only_organizer_adds_guest(self):
        services.add_member(self.tontine, self.bob, self.bob)
        with self.assertRaises(PermissionDenied):
            services.add_guest(self.tontine, self.bob, "Léontine")
        self.assertFalse(User.objects.filter(first_name="Léontine").exists())

    def test_guest_counts_in_plan_limit_and_leaves_no_orphan(self):
        for i in range(14):
            services.add_guest(self.tontine, self.org, f"Membre {i}")
        with self.assertRaises(ValidationError):
            services.add_guest(self.tontine, self.org, "De trop")
        self.assertFalse(User.objects.filter(first_name="De trop").exists())

    def test_archive_frees_a_slot(self):
        from billing.services import open_tontines

        services.archive_tontine(self.tontine, self.org)
        self.assertEqual(open_tontines(self.org).count(), 0)
        with self.assertRaisesMessage(ValidationError, "archivée"):
            services.join_by_code(self.bob, self.tontine.invite_code)

    def test_cannot_archive_running_tontine(self):
        self.launch()
        with self.assertRaises(ValidationError):
            services.archive_tontine(self.tontine, self.org)

    def test_code_with_spaces(self):
        code = self.tontine.invite_code
        self.assertEqual(services.find_by_code(f" {code[:4]} {code[4:].lower()} "), self.tontine)
        self.assertIsNone(services.find_by_code(""))

    def test_invitation_page_then_signup_joins(self):
        url = f"{reverse('tontine_join')}?code={self.tontine.invite_code}"
        page = self.client.get(url)
        self.assertContains(page, "Tontine du marché")
        self.assertContains(page, "10\u202f000 FCFA")
        signup = f"{reverse('signup')}?next=%2Ftontines%2Frejoindre%2F%3Fcode%3D{self.tontine.invite_code}"
        self.assertContains(page, signup)
        resp = self.client.post(signup, {
            "username": "Fifamè", "password1": "Soleil-2026!", "password2": "Soleil-2026!",
        })
        # Le code de secours s'affiche ; la personne est déjà dans le groupe.
        self.assertContains(resp, "Bienvenue dans")
        self.assertRedirects(self.client.get(url), reverse("tontine_detail", args=[self.tontine.pk]))

    def test_join_without_code_needs_login(self):
        for url in (reverse("tontine_join"), f"{reverse('tontine_join')}?code=NOPE"):
            self.assertIn(reverse("login"), self.client.get(url)["Location"])
        self.assertIn(reverse("login"), self.client.post(reverse("tontine_join"), {"code": "X"})["Location"])

    def test_whatsapp_link_keeps_special_characters(self):
        self.tontine.name = "Amies & Cie"
        self.tontine.save()
        self.client.force_login(self.org)
        page = self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))
        self.assertContains(page, "Amies%20%26%20Cie")


class TontineFormTests(TestCase):
    def form(self, **kwargs):
        return TontineForm({
            "name": "T", "contribution_amount": "5000", "currency": "XOF",
            "frequency": "MENSUELLE", "start_date": timezone.localdate().isoformat(), **kwargs,
        })

    def test_thousands_separators(self):
        for typed in ("10.000", "10 000", "10000"):
            form = self.form(contribution_amount=typed)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data["contribution_amount"], Decimal("10000"))

    def test_unknown_currency_and_old_date_refused(self):
        self.assertIn("currency", self.form(currency="FCF").errors)
        self.assertIn("start_date", self.form(start_date="2016-12-23").errors)

    def test_benin_time(self):
        from datetime import datetime, timezone as tz

        self.assertEqual(timezone.localdate(datetime(2026, 12, 24, 23, 30, tzinfo=tz.utc)), date(2026, 12, 25))


class PortraitTests(Fixture):
    def parts(self, **changes):
        return {**faces.PRESETS["foulard"], "cheveux": "#1d1210", **changes}

    def test_compose_a_face_then_back_to_initials(self):
        self.client.force_login(self.org)
        self.assertContains(self.client.get(reverse("dashboard")), "Choisis ton visage")
        self.client.post(reverse("portrait"), self.parts(coiffe="voile", tissu="#7a4fd0"))
        self.org.refresh_from_db()
        chosen = faces.decode(self.org.portrait)
        self.assertEqual((chosen["coiffe"], chosen["tissu"], chosen["habit"]), ("voile", "#7a4fd0", "#a3124a"))
        self.assertContains(self.client.get(reverse("dashboard")), 'visage.svg#voile" color="#7a4fd0"')
        self.assertContains(self.client.get(reverse("portrait")), 'value="voile" checked')
        self.client.post(reverse("portrait"), {"action": "initials"})
        self.org.refresh_from_db()
        self.assertEqual(self.org.portrait, "")

    def test_unknown_or_missing_part_is_refused(self):
        self.client.force_login(self.org)
        for data in (self.parts(peau="<script>"), {"peau": "#4f2d1b"}, {}):
            self.assertContains(self.client.post(reverse("portrait"), data), "Choisis un des visages")
            self.org.refresh_from_db()
            self.assertEqual(self.org.portrait, "")

    def test_existing_portrait_still_shows_and_opens_in_the_editor(self):
        self.org.portrait = "kufi"
        self.org.save()
        self.client.force_login(self.org)
        self.assertContains(self.client.get(reverse("dashboard")), "portraits.svg#kufi")
        self.assertContains(self.client.get(reverse("portrait")), 'value="kufi" checked')

    def test_login_is_required(self):
        self.assertEqual(self.client.get(reverse("portrait")).status_code, 302)

    def test_next_stays_on_this_site(self):
        self.client.force_login(self.org)
        url = f"{reverse('portrait')}?bienvenue=1&next=https://pirate.example/"
        self.assertNotContains(self.client.get(url), "pirate.example/\"")
        self.assertRedirects(self.client.post(url, self.parts()), reverse("dashboard"))

    def test_codes(self):
        for name, parts in faces.PRESETS.items():
            code = faces.encode(parts)
            self.assertLessEqual(len(code), 20)
            self.assertEqual({**faces.decode(code), **parts}, faces.decode(code), name)
        for wrong in ("", "v", "foulard", "vzzzzzzzzzzz", "v00000000000\n", None):
            self.assertIsNone(faces.decode(wrong))

    def test_every_part_exists_in_the_drawings(self):
        portraits = (settings.BASE_DIR / "static/img/portraits.svg").read_text()
        for value in User.Portrait.values:
            self.assertIn(f'<symbol id="{value}"', portraits)
            self.assertIn(value, faces.PRESETS)
        pieces = (settings.BASE_DIR / "static/img/visage.svg").read_text()
        for symbol, _, _ in faces.LAYERS:
            self.assertIn(f'<symbol id="{symbol}"', pieces)


class PaymentFlowTests(Fixture):
    """Les blocages trouvés par l'étude de l'interaction."""

    def setUp(self):
        super().setUp()
        self.round = self.launch()
        self.url = reverse("contribution_add", args=[self.round.pk])

    def data(self, member, **changes):
        part = self.part(member)
        return {"participation": part.pk, "amount": "10000", "method": "MOBILE_MONEY",
                "paid_on": timezone.localdate().isoformat(), "reference": "TX-42", **changes}

    def declare(self, member, **changes):
        self.client.force_login(member)
        return self.client.post(self.url, self.data(member, **changes))

    def test_refused_amount_keeps_everything_typed(self):
        page = self.declare(self.bob, amount="99999999")
        self.assertContains(page, "Il reste")
        self.assertContains(page, 'value="TX-42"')
        self.assertEqual(page.context["own_form"]["method"].value(), "MOBILE_MONEY")
        self.assertFalse(Contribution.objects.exists())
        self.assertContains(self.declare(self.bob, amount=""), 'value="TX-42"')

    def test_button_follows_what_the_member_has_paid(self):
        page = reverse("tontine_detail", args=[self.tontine.pk])
        self.client.force_login(self.bob)
        self.assertContains(self.client.get(page), "J'ai payé")
        self.declare(self.bob, amount=str(int(self.tontine.contribution_amount)))
        self.assertContains(self.client.get(page), "Ton paiement est en attente")
        self.assertNotContains(self.client.get(page), "J'ai payé")
        services.confirm_contributions(self.org, Contribution.objects.values_list("pk", flat=True))
        self.assertContains(self.client.get(page), "Tu as payé ce tour")

    def test_confirm_all_only_touches_listed_payments_and_checks_rights(self):
        amount = str(int(self.tontine.contribution_amount))
        self.declare(self.bob, amount=amount)
        first = Contribution.objects.get()
        self.declare(self.carla, amount=amount)
        second = Contribution.objects.exclude(pk=first.pk).get()
        url = reverse("contributions_confirm")
        self.client.post(url, {"contribution": [first.pk, second.pk]})  # simple membre
        self.assertEqual(Contribution.objects.filter(status="EN_ATTENTE").count(), 2)
        self.client.force_login(self.org)
        self.assertContains(self.client.get(reverse("dashboard")), "Tout confirmer (2)")
        self.client.post(url, {"contribution": [first.pk, "x"]})
        second.refresh_from_db()
        self.assertEqual(second.status, "EN_ATTENTE")
        self.client.post(url, {"contribution": [first.pk, second.pk]})
        self.assertFalse(Contribution.objects.filter(status="EN_ATTENTE").exists())

    def test_collector_cannot_confirm_own_payment_with_the_others(self):
        Participation.objects.filter(tontine=self.tontine, user=self.bob).update(role=Participation.Role.COLLECTOR)
        self.declare(self.bob, amount=str(int(self.tontine.contribution_amount)))
        own = Contribution.objects.get()
        self.assertEqual(services.confirm_contributions(self.bob, [own.pk]), 0)


class OwnPaymentTests(Fixture):
    """« J'ai payé » : on saisit le montant, puis c'est en attente jusqu'à la confirmation."""

    def setUp(self):
        super().setUp()
        self.round = self.launch()
        self.page = reverse("round_detail", args=[self.round.pk])

    def pay(self, user, amount="10000", member=None):
        self.client.force_login(user)
        return self.client.post(reverse("contribution_add", args=[self.round.pk]), {
            "participation": self.part(member or user).pk, "amount": amount, "method": "ESPECES",
            "paid_on": timezone.localdate().isoformat(),
        }, follow=True)

    def state(self, user):
        return next(r["state"] for r in services.round_status(self.round)["rows"] if r["participation"].user == user)

    def test_amount_is_typed_by_the_member(self):
        self.client.force_login(self.bob)
        form = self.client.get(self.page).context["own_form"]
        self.assertIsNone(form["amount"].value())
        self.assertContains(self.pay(self.bob, amount=""), "Écris le montant que tu as versé.")
        self.assertFalse(Contribution.objects.exists())
        self.assertContains(self.pay(self.bob, amount="4000"), "4\u202f000 FCFA déclarés")
        self.assertEqual((self.state(self.bob), Contribution.objects.get().amount), ("pending", Decimal("4000")))

    def test_organizer_waits_for_the_other_collector(self):
        services.set_member_role(self.tontine, self.org, self.part(self.bob), Participation.Role.COLLECTOR)
        self.assertContains(self.pay(self.org), "un collecteur doit le confirmer")
        own = Contribution.objects.get()
        self.assertEqual(own.status, Contribution.Status.PENDING)
        self.assertNotContains(self.client.get(self.page), reverse("contribution_confirm", args=[own.pk]))
        self.assertEqual(services.dashboard_data(self.org)["to_review_count"], 0)
        self.assertEqual(services.confirm_contributions(self.org, [own.pk]), 0)
        with self.assertRaises(ValidationError):
            services.review_contribution(own, self.org, approve=True)
        services.review_contribution(own, self.bob, approve=True)
        self.assertEqual(self.state(self.org), "paid")

    def test_organizer_alone_confirms_in_a_second_step(self):
        self.assertContains(self.pay(self.org), "Tu es le seul collecteur")
        own = Contribution.objects.get()
        self.assertEqual(own.status, Contribution.Status.PENDING)
        self.assertEqual(services.dashboard_data(self.org)["to_review"], [own])
        services.review_contribution(own, self.org, approve=True)
        self.assertEqual(self.state(self.org), "paid")

    def test_collector_records_others_directly_and_not_himself_in_that_form(self):
        self.client.force_login(self.org)
        choices = [str(value) for value, _ in self.client.get(self.page).context["form"].fields["participation"].choices]
        self.assertNotIn(str(self.part(self.org).pk), choices)
        self.pay(self.org, member=self.bob)
        self.assertEqual(self.state(self.bob), "paid")

    def test_member_cannot_declare_for_someone_else(self):
        self.pay(self.bob, member=self.carla)
        self.assertFalse(Contribution.objects.exists())


class SignupFromInvitationTests(Fixture):
    def signup(self):
        invite = f"{reverse('tontine_join')}?code={self.tontine.invite_code}"
        url = f"{reverse('signup')}?{urlencode({'next': invite})}"
        self.assertContains(self.client.get(url), "Créer mon compte et rejoindre")
        return self.client.post(url, {
            "username": "Afi", "password1": "Karite-2026", "password2": "Karite-2026",
        })

    def test_signup_joins_then_offers_a_face(self):
        page = self.signup()
        user = User.objects.get(username="Afi")
        self.assertIsNotNone(services.get_participation(self.tontine, user))
        detail = reverse("tontine_detail", args=[self.tontine.pk])
        self.assertIn("bienvenue=1", page.context["target"])
        welcome = self.client.get(page.context["target"])
        self.assertContains(welcome, "Plus tard")
        self.assertContains(welcome, f'href="{detail}"')

    def test_full_group_still_creates_the_account(self):
        with patch("tontines.services.join_by_code", side_effect=ValidationError("Le groupe est complet.")):
            page = self.signup()
        self.assertContains(page, "Le groupe est complet.")
        self.assertTrue(User.objects.filter(username="Afi").exists())


class HiveTests(Fixture):
    def page(self):
        self.client.force_login(self.org)
        return self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))

    def test_states_of_an_overdue_round(self):
        round_obj = self.launch()
        services.record_contribution(
            round_obj, self.bob, self.part(self.bob), method="ESPECES", paid_on=timezone.localdate()
        )
        response = self.page()
        self.assertContains(response, 'class="cell cell-pending"', count=1)
        self.assertContains(response, 'class="cell cell-late cell-receives"', count=1)
        self.assertContains(response, "en retard")

    def test_each_paid_member_sends_a_coin_to_the_pot(self):
        round_obj = self.launch()
        self.assertNotContains(self.page(), 'class="coin"')
        services.record_contribution(
            round_obj, self.org, self.part(self.bob), method="ESPECES", paid_on=timezone.localdate()
        )
        self.assertContains(self.page(), 'class="coin"', count=1)
        self.assertContains(self.page(), "--beat: 8.00s")

    def test_public_example_is_not_animated(self):
        self.assertNotContains(self.client.get(reverse("discover")), "data-hive")
        self.assertContains(self.page(), "data-hive-pause")

    def test_partial_cell_is_filled_to_the_paid_share(self):
        round_obj = self.launch()
        round_obj.due_date = timezone.localdate() + timedelta(days=3)
        round_obj.save()
        services.record_contribution(
            round_obj, self.org, self.part(self.bob), amount=Decimal("4000"),
            method="ESPECES", paid_on=timezone.localdate(),
        )
        self.assertContains(self.page(), "--share: 0.40")

    def test_positions_are_not_localised(self):
        self.launch()
        self.assertContains(self.page(), "--x: 0.5; --y: 0")

    def test_large_group_is_capped(self):
        people = [make_user(f"m{i}") for i in range(30)]
        for user in people:
            Participation.objects.create(tontine=self.tontine, user=user)
        self.assertContains(self.page(), "<b>+8</b>")


class HomeDataTests(Fixture):
    def test_late_payment_and_next_payout(self):
        self.launch()
        data = home_data(self.bob)
        self.assertTrue(data["to_pay_late"])
        self.assertEqual(data["to_pay"].number, 1)
        self.assertEqual(data["next_payout"].number, 2)
        self.assertEqual(data["next_payout"].pot, Decimal("30000"))

    def test_next_payment_skips_what_awaits_confirmation(self):
        self.tontine.start_date = timezone.localdate() + timedelta(days=3)
        self.tontine.save()
        round_obj = self.launch()
        self.assertEqual(home_data(self.bob)["to_pay"].number, 1)
        services.record_contribution(
            round_obj, self.bob, self.part(self.bob), method="ESPECES", paid_on=timezone.localdate()
        )
        self.assertEqual(home_data(self.bob)["to_pay"].number, 2)

    def test_partial_payment_leaves_the_rest(self):
        self.tontine.start_date = timezone.localdate() + timedelta(days=3)
        self.tontine.save()
        round_obj = self.launch()
        self.pay_confirmed(round_obj, self.org, Decimal("4000"))
        self.assertEqual(home_data(self.org)["to_pay"].my_remaining, Decimal("6000"))

    def test_suspended_tontine_asks_for_nothing(self):
        self.launch()
        services.set_suspended(self.tontine, self.org, True)
        data = home_data(self.bob)
        self.assertIsNone(data["to_pay"])
        self.assertIsNone(data["next_payout"])


class ReplaceMemberTests(Fixture):
    """Ordre de passage : awa (tour 1), bob (tour 2), carla (tour 3)."""

    def setUp(self):
        super().setUp()
        self.first = self.launch()
        self.dede = make_user("dede")

    def pay(self, user, number, amount=None):
        return self.pay_confirmed(self.tontine.rounds.get(number=number), user, amount)

    def replace(self, user, **kwargs):
        return services.replace_member(self.tontine, self.org, self.part(user), **(kwargs or {"new_user": self.dede}))

    def test_history_stays_and_newcomer_takes_the_turn(self):
        self.pay(self.bob, 1)
        services.close_round(self.first, self.org)
        new = self.replace(self.bob)
        self.assertEqual((new.first_round, new.position), (2, 2))
        self.assertEqual(self.tontine.rounds.get(number=2).beneficiary, new)
        # Tour 1 : bob reste marqué payé, dede n'y doit rien.
        status = services.round_status(self.tontine.rounds.get(number=1))
        self.assertIn(self.part(self.bob), status["confirmed"])
        self.assertNotIn(new, status["members"])
        self.assertEqual(status["expected"], Decimal("30000"))
        # Tour 2 : l'inverse.
        members = services.round_status(self.tontine.rounds.get(number=2))["members"]
        self.assertIn(new, members)
        self.assertNotIn(self.part(self.bob), members)
        self.assertFalse(services.can_view(self.tontine, self.bob))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.MEMBER_REPLACED).exists())
        self.assertEqual(services.dashboard_data(self.dede)["my_late"], [])

    def test_paid_open_round_stays_with_the_former_member(self):
        paid = self.pay(self.carla, 1)
        new = self.replace(self.carla)
        self.assertEqual(new.first_round, 2)
        with self.assertRaisesMessage(ValidationError, "ne participe pas à ce tour"):
            self.pay(self.dede, 1)
        # Correction après coup : le collecteur peut encore ressaisir pour l'ancien membre.
        services.cancel_contribution(paid, self.org, "erreur")
        self.assertEqual(self.pay(self.carla, 1).status, Contribution.Status.CONFIRMED)

    def test_refused_when_partly_paid(self):
        self.pay(self.carla, 1, 4000)
        with self.assertRaisesMessage(ValidationError, "déjà versé une partie"):
            self.replace(self.carla)

    def test_refused_after_receiving_the_pot(self):
        for user in (self.bob, self.carla, self.org):
            self.pay(user, 1)
            self.pay(user, 2)
        services.close_round(self.first, self.org)
        services.close_round(self.tontine.rounds.get(number=2), self.org)
        with self.assertRaisesMessage(ValidationError, "déjà eu son tour"):
            self.replace(self.bob)

    def test_refused_for_organizer_member_and_outsider(self):
        with self.assertRaises(ValidationError):
            self.replace(self.org)
        with self.assertRaises(ValidationError):
            self.replace(self.bob, new_user=self.carla)
        with self.assertRaises(PermissionDenied):
            services.replace_member(self.tontine, self.carla, self.part(self.bob), new_user=self.dede)
        self.replace(self.bob)
        with self.assertRaises(ValidationError):
            self.replace(self.carla, new_user=self.bob)

    def test_whole_tontine_finishes_with_a_guest(self):
        url = reverse("member_replace", args=[self.tontine.pk, self.part(self.bob).pk])
        self.client.force_login(self.org)
        self.assertContains(self.client.get(url), "à partir du tour 1")
        self.assertContains(self.client.post(url, {}), "Remplis un seul des deux champs")
        self.client.post(url, {"name": "Maman Léontine"})
        guest = User.objects.get(first_name="Maman Léontine")
        for number in (1, 2, 3):
            for user in (self.org, guest, self.carla):
                self.pay(user, number)
            round_obj = self.tontine.rounds.get(number=number)
            self.assertEqual(services.round_status(round_obj)["missing"], 0)
            services.close_round(round_obj, self.org)
        self.tontine.refresh_from_db()
        self.assertEqual(self.tontine.status, Tontine.Status.COMPLETED)

    def test_pages_render_after_replacement(self):
        self.pay(self.bob, 1)
        self.replace(self.bob)
        self.client.force_login(self.org)
        self.assertContains(self.client.get(reverse("round_detail", args=[self.first.pk])), "Remplacé depuis")
        self.assertContains(self.client.get(reverse("tontine_detail", args=[self.tontine.pk])), "dede")
        self.client.force_login(self.carla)
        url = reverse("member_replace", args=[self.tontine.pk, self.part(self.dede).pk])
        self.assertEqual(self.client.get(url).status_code, 403)


class LateJoinTests(Fixture):
    """Rejoindre après le lancement : un tour s'ajoute à la fin."""

    def join(self, user):
        services.join_by_code(user, self.tontine.invite_code)
        return self.part(user)

    def payers(self, number):
        return {p.user.username for p in self.tontine.rounds.get(number=number).members()}

    def close(self, number):
        round_obj = self.tontine.rounds.get(number=number)
        for p in round_obj.members():
            self.pay_confirmed(round_obj, p.user)
        return services.close_round(round_obj, self.org)

    def assert_everyone_gets_what_they_give(self):
        rounds = list(self.tontine.rounds.order_by("number"))
        for p in self.tontine.active_participations():
            given = sum(1 for r in rounds if r.members().filter(pk=p.pk).exists())
            received = sum(r.members().count() for r in rounds if r.beneficiary_id == p.pk)
            self.assertEqual(given, received, p.user.username)

    def test_newcomer_gets_a_final_round(self):
        # Le tour 1 est échu depuis 5 jours : le nouveau n'y est pas en retard.
        self.launch()
        newcomer = self.join(self.outsider)
        last = self.tontine.rounds.get(number=4)
        self.assertEqual((newcomer.first_round, newcomer.position), (2, 4))
        self.assertEqual(last.beneficiary, newcomer)
        self.assertEqual(last.due_date, add_months(self.tontine.start_date, 3))
        self.assertEqual(self.payers(1), {"awa", "bob", "carla"})
        self.assertEqual(self.payers(2), {"awa", "bob", "carla", "intrus"})
        self.assertEqual(self.payers(4), {"bob", "carla", "intrus"})
        self.assert_everyone_gets_what_they_give()

    def test_newcomer_pays_the_current_round_when_not_overdue(self):
        self.tontine.start_date = timezone.localdate()
        self.tontine.save()
        self.launch()
        self.assertEqual(self.join(self.outsider).first_round, 1)
        self.assertIsNone(self.part(self.org).last_round)
        self.assertEqual(self.payers(1), self.payers(4))
        self.assert_everyone_gets_what_they_give()

    def test_several_newcomers_until_the_end(self):
        self.launch()
        self.close(1)
        self.join(self.outsider)
        self.close(2)
        Tontine.objects.filter(pk=self.tontine.pk).update(status=Tontine.Status.SUSPENDED)
        self.join(make_user("dado"))
        Tontine.objects.filter(pk=self.tontine.pk).update(status=Tontine.Status.ACTIVE)
        self.assert_everyone_gets_what_they_give()
        for number in (3, 4, 5):
            self.close(number)
        self.tontine.refresh_from_db()
        self.assertEqual(self.tontine.status, Tontine.Status.COMPLETED)

    def test_member_who_stops_early_is_not_asked_to_pay(self):
        self.launch()
        self.close(1)
        self.join(self.outsider)
        self.tontine.rounds.filter(number__in=(2, 3)).update(status=Round.Status.CLOSED)
        self.tontine.rounds.filter(number=4).update(due_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(services.dashboard_data(self.org)["my_late"], [])
        self.assertEqual(len(services.dashboard_data(self.bob)["my_late"]), 1)
        self.assertFalse(any("en retard" in i["text"] for i in notifications.for_user(self.org)))
        self.assertTrue(any("en retard" in i["text"] for i in notifications.for_user(self.bob)))
        self.tontine.rounds.filter(number=4).update(due_date=timezone.localdate() + timedelta(days=9))
        self.assertIsNone(home_data(self.org)["to_pay"])
        self.assertEqual(home_data(self.bob)["to_pay"].number, 4)

    def test_replacement_keeps_the_last_round(self):
        # Awa et Bob ont des tours échus : Bob ne cotise pas pour la nouvelle personne.
        self.tontine.start_date = timezone.localdate() - timedelta(days=40)
        self.tontine.save()
        self.launch()
        self.join(self.outsider)
        self.assertEqual(self.part(self.bob).last_round, 3)
        newcomer = services.replace_member(self.tontine, self.org, self.part(self.bob), guest_name="Dossou")
        self.assertEqual(newcomer.last_round, 3)
        self.assertEqual(self.payers(4), {"carla", "intrus"})

    def test_newcomer_can_be_replaced(self):
        self.launch()
        self.join(self.outsider)
        guest = services.replace_member(self.tontine, self.org, self.part(self.outsider), guest_name="Dossou")
        self.assertEqual(guest.first_round, 2)
        with self.assertRaisesMessage(ValidationError, "ne peut pas y revenir"):
            self.join(self.outsider)

    def test_member_limit_still_applies(self):
        from billing.models import SubscriptionPlan

        self.launch()
        SubscriptionPlan.objects.filter(code="FREE").update(max_members_per_tontine=4)
        self.join(self.outsider)
        with self.assertRaisesMessage(ValidationError, "a atteint 4 membres"):
            self.join(make_user("dado"))
        self.assertEqual(self.tontine.rounds.count(), 4)
        self.client.force_login(self.org)
        page = self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))
        self.assertContains(page, "Le groupe est complet")
        self.assertNotContains(page, "Inviter sur WhatsApp")
        self.client.logout()
        page = self.client.get(reverse("tontine_join"), {"code": self.tontine.invite_code})
        self.assertContains(page, "Le groupe est complet")

    def test_invitation_stays_visible_after_launch(self):
        self.launch()
        self.client.force_login(self.org)
        page = self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))
        self.assertContains(page, "Inviter sur WhatsApp", count=1)
        self.assertContains(page, reverse("guest_add", args=[self.tontine.pk]))
        self.client.post(reverse("guest_add", args=[self.tontine.pk]), {"name": "Maman Rose"})
        self.assertEqual(self.tontine.rounds.count(), 4)

    def test_link_explains_then_signup_joins(self):
        self.launch()
        link = f"{reverse('tontine_join')}?code={self.tontine.invite_code}"
        page = self.client.get(link)
        self.assertContains(page, "Tu cotises à partir du tour 2")
        self.assertContains(page, "3 cotisations versées")
        self.assertContains(page, "Créer mon compte et rejoindre")
        page = self.client.get(f"{reverse('signup')}?{urlencode({'next': link})}")
        self.assertEqual(page.context["invited"], self.tontine)
        self.client.force_login(self.outsider)
        self.assertContains(self.client.get(link), "Tu cotises à partir du tour 2")
        self.client.post(link, {"code": self.tontine.invite_code})
        self.assertEqual(self.part(self.outsider).first_round, 2)

    def test_whole_group_is_notified(self):
        self.launch()
        self.join(self.outsider)
        self.assertTrue(any("intrus a rejoint" in i["text"] for i in notifications.for_user(self.bob)))


class LeaveAndAdminTests(Fixture):
    def test_member_leaves_draft_alone(self):
        services.add_member(self.tontine, self.bob, self.bob)
        self.client.force_login(self.bob)
        url = reverse("member_remove", args=[self.tontine.pk, self.part(self.bob).pk])
        self.assertRedirects(self.client.post(url), reverse("dashboard"))
        self.assertFalse(services.can_view(self.tontine, self.bob))

    def test_member_cannot_remove_another_or_leave_once_launched(self):
        self.launch()
        with self.assertRaises(ValidationError):
            services.remove_member(self.tontine, self.bob, self.part(self.bob))
        with self.assertRaises(PermissionDenied):
            services.remove_member(self.tontine, self.bob, self.part(self.carla))

    def test_add_member_by_typed_name(self):
        make_user("Maman_Rachidath")
        self.client.force_login(self.org)
        self.client.post(reverse("member_add", args=[self.tontine.pk]), {"username": "maman rachidath"})
        self.assertEqual(self.tontine.active_participations().count(), 2)

    def test_admin_cannot_change_money_records(self):
        first = self.launch()
        c = services.record_contribution(first, self.org, self.part(self.bob),
                                         method="ESPECES", paid_on=timezone.localdate())
        boss = User.objects.create_superuser(username="chef", password="x")
        self.client.force_login(boss)
        for model, pk in (("contribution", c.pk), ("round", first.pk), ("tontine", self.tontine.pk),
                          ("participation", self.part(self.bob).pk)):
            base = f"/admin/tontines/{model}/{pk}"
            self.assertEqual(self.client.get(f"{base}/change/").status_code, 200)
            self.assertEqual(self.client.post(f"{base}/change/", {"amount": "1"}).status_code, 403)
            self.assertEqual(self.client.post(f"{base}/delete/", {"post": "yes"}).status_code, 403)

    def test_errors_say_tu(self):
        self.client.force_login(self.org)
        page = self.client.post(reverse("tontine_create"), {
            "name": "x", "contribution_amount": "abc", "currency": "XOF",
            "frequency": "MENSUELLE", "start_date": "demain",
        })
        self.assertNotContains(page, "Saisissez")


class ReminderTests(Fixture):
    def setUp(self):
        super().setUp()
        self.round = self.launch()

    def page(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("round_detail", args=[self.round.pk]))

    def test_collector_gets_ready_messages(self):
        services.record_contribution(
            self.round, self.org, self.part(self.bob), amount=Decimal("4000"),
            method="ESPECES", paid_on=timezone.localdate(),
        )
        data = self.page(self.org).context["reminders"]
        # Pas soi-même : seulement bob (partiel) et carla.
        self.assertEqual([m["user"].username for m in data["members"]], ["bob", "carla"])
        text = unquote(data["members"][0]["url"])
        self.assertIn("6\u202f000 FCFA", text)
        self.assertIn(f"/tours/{self.round.pk}/", text)

    def test_group_message_names_nobody(self):
        text = unquote(self.page(self.org).context["reminders"]["group"])
        self.assertIn("2 cotisations", text)
        self.assertNotIn("bob", text)
        self.assertNotIn("carla", text)

    def test_member_cannot_remind(self):
        response = self.page(self.bob)
        self.assertIsNone(response.context["reminders"])
        self.assertNotContains(response, 'id="relancer"')

    def test_nobody_left_to_remind(self):
        for user in (self.bob, self.carla):
            services.record_contribution(
                self.round, self.org, self.part(user), method="ESPECES", paid_on=timezone.localdate()
            )
        self.assertIsNone(self.page(self.org).context["reminders"])


class ShareTests(Fixture):
    def test_only_after_receipt_and_only_for_the_beneficiary(self):
        round_obj = self.launch()
        services.record_contribution(
            round_obj, self.org, self.part(self.bob), method="ESPECES", paid_on=timezone.localdate()
        )
        url = reverse("round_share", args=[round_obj.pk])
        self.client.force_login(self.org)
        self.assertEqual(self.client.get(url).status_code, 404)
        services.close_round(round_obj, self.org)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertRedirects(self.client.post(reverse("round_receive", args=[round_obj.pk])), url)
        page = self.client.get(url)
        # Le message prêt à envoyer ne contient ni montant ni nom du groupe.
        link = re.search(r'href="(https://wa\.me/[^"]+)"', page.content.decode())[1]
        self.assertNotIn("000", unquote(link))
        self.assertNotIn("marché", unquote(link))
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(url).status_code, 404)


class GoalTests(Fixture):
    def test_goal_is_private_and_shown_at_home(self):
        self.launch()
        self.client.force_login(self.bob)
        url = reverse("goal_update", args=[self.tontine.pk])
        self.client.post(url, {"goal": "Ma machine à coudre"})
        self.assertEqual(self.part(self.bob).goal, "Ma machine à coudre")
        self.assertContains(self.client.get(reverse("dashboard")), "Ma machine à coudre")
        self.client.force_login(self.org)
        page = self.client.get(reverse("tontine_detail", args=[self.tontine.pk]))
        self.assertNotContains(page, "Ma machine à coudre")

    def test_outsider_cannot_write(self):
        self.client.force_login(self.outsider)
        response = self.client.post(reverse("goal_update", args=[self.tontine.pk]), {"goal": "x"})
        self.assertEqual(response.status_code, 404)


class BusinessTests(Fixture):
    def test_adds_up_work_groups_per_currency(self):
        self.tontine.group_type = Tontine.GroupType.WORK
        self.tontine.save()
        self.launch()
        data = business_data(self.org)
        self.assertEqual([t["tontine"] for t in data["teams"]], [self.tontine])
        self.assertEqual(data["totals"][0]["expected"], Decimal("30000"))
        self.assertEqual(data["totals"][0]["missing"], 3)
        self.assertEqual(data["totals"][0]["late"], 1)
        self.client.force_login(self.org)
        self.assertContains(self.client.get(reverse("business")), "3 paiements manquants")
        self.assertContains(self.client.get(reverse("dashboard")), reverse("business"))

    def test_simple_member_and_other_groups_are_left_out(self):
        self.launch()
        self.assertEqual(business_data(self.org)["teams"], [])
        self.tontine.group_type = Tontine.GroupType.WORK
        self.tontine.save()
        self.assertEqual(business_data(self.bob)["teams"], [])

    def test_group_type_is_saved_from_the_form(self):
        self.client.force_login(self.outsider)
        self.assertContains(self.client.get(reverse("tontine_create") + "?groupe=TRAVAIL"), 'value="TRAVAIL" checked')
        self.client.post(reverse("tontine_create"), {
            "group_type": "TRAVAIL", "name": "Atelier", "contribution_amount": "5000", "currency": "XOF",
            "frequency": "MENSUELLE", "start_date": timezone.localdate().isoformat(),
        })
        self.assertEqual(Tontine.objects.get(name="Atelier").group_type, "TRAVAIL")


class ScreenTests(Fixture):
    """Liste des tontines, page d'un tour et invitation."""

    def test_list_groups_tontines_by_status(self):
        self.client.force_login(self.org)
        page = self.client.get(reverse("tontine_list"))
        self.assertEqual([title for title, _ in page.context["groups"]], ["En préparation"])
        self.launch()
        page = self.client.get(reverse("tontine_list"))
        self.assertEqual([title for title, _ in page.context["groups"]], ["En cours"])
        self.assertContains(page, "Collecté pour le tour 1")

    def test_empty_list_offers_to_start(self):
        self.client.force_login(make_user("seule"))
        self.assertContains(self.client.get(reverse("tontine_list")), "Ta première tontine")

    def test_payments_to_confirm_come_first(self):
        r1 = self.launch()
        services.record_contribution(
            r1, self.carla, self.part(self.carla), amount=Decimal("1000"),
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )
        self.client.force_login(self.org)
        rows = self.client.get(reverse("round_detail", args=[r1.pk])).context["rows"]
        self.assertEqual(rows[0]["participation"].user, self.carla)

    def test_member_sees_the_form_before_the_list(self):
        r1 = self.launch()
        url = reverse("round_detail", args=[r1.pk])
        self.client.force_login(self.bob)
        page = self.client.get(url).content.decode()
        self.assertEqual(page.count("J'ai payé</h2>"), 1)
        self.assertLess(page.index("J'ai payé</h2>"), page.index("Qui a payé ?"))
        self.client.force_login(self.org)
        page = self.client.get(url).content.decode()
        self.assertEqual(page.count("Enregistrer une cotisation</h2>"), 1)
        self.assertGreater(page.index("Enregistrer une cotisation</h2>"), page.index("Qui a payé ?"))

    def test_invitation_only_shows_the_organizer(self):
        services.add_member(self.tontine, self.bob, self.bob)
        services.add_member(self.tontine, self.org, self.carla)
        page = self.client.get(reverse("tontine_join"), {"code": self.tontine.invite_code})
        self.assertContains(page, self.tontine.created_by.display_name)
        for member in (self.bob, self.carla):
            self.assertNotContains(page, member.display_name)


class NotificationTests(Fixture):
    """La cloche : rappels, paiements et vie du groupe."""

    def texts(self, user):
        user = type(user).objects.get(pk=user.pk)
        return [item["text"] for item in notifications.for_user(user)]

    def due(self, round_obj, days):
        round_obj.due_date = timezone.localdate() + timedelta(days=days)
        round_obj.save()

    def declare(self, round_obj, user, amount="10000"):
        return services.record_contribution(
            round_obj, user, self.part(user), amount=Decimal(amount),
            method=Contribution.Method.CASH, paid_on=timezone.localdate(),
        )

    def test_reminder_follows_the_due_date(self):
        r1 = self.launch()
        for days, expected in ((4, None), (3, "à payer avant"), (0, "à payer aujourd'hui"), (-1, "en retard")):
            self.due(r1, days)
            found = [t for t in self.texts(self.bob) if "payer" in t or "retard" in t]
            self.assertEqual(len(found), 1 if expected else 0, days)
            if expected:
                self.assertIn(expected, found[0])

    def test_no_reminder_once_declared_or_paid(self):
        r1 = self.launch()
        self.due(r1, 0)
        payment = self.declare(r1, self.bob, "4000")
        self.assertFalse(any("à payer" in t for t in self.texts(self.bob)))
        self.assertTrue(any("bob dit avoir payé" in t for t in self.texts(self.org)))
        self.assertFalse(any("dit avoir payé" in t for t in self.texts(self.carla)))
        services.review_contribution(payment, self.org, approve=True)
        texts = self.texts(self.bob)
        self.assertTrue(any("awa a confirmé ton paiement" in t for t in texts))
        self.assertTrue(any("6\u202f000 FCFA à payer aujourd'hui" in t for t in texts))

    def test_unpaid_names_and_other_groups_stay_out(self):
        r1 = self.launch()
        services.close_round(r1, self.org)
        texts = self.texts(self.bob)
        self.assertTrue(any("Tour 1 clôturé" in t for t in texts))
        self.assertFalse(any("Impayés" in t for t in texts))
        self.assertEqual(self.texts(self.outsider), [])

    def test_reading_clears_the_bell(self):
        self.due(self.launch(), 0)
        self.client.force_login(self.bob)
        self.assertRegex(self.client.get(reverse("tontine_list")).content.decode(), r"Notifications, \d+ non lue")
        self.assertContains(self.client.get(reverse("notifications")), "Nouveau")
        self.assertNotContains(self.client.get(reverse("tontine_list")), "non lue")
        self.assertContains(self.client.get(reverse("notifications")), "Déjà vu")

    def test_choices_are_respected(self):
        self.due(self.launch(), 0)
        self.client.force_login(self.bob)
        self.client.post(reverse("settings"), {"action": "notifications", "notify_payments": "on"})
        self.assertEqual(self.texts(self.bob), [])
        self.client.post(reverse("settings"), {"action": "notifications", "notify_reminders": "on"})
        self.assertTrue(any("à payer aujourd'hui" in t for t in self.texts(self.bob)))


class NewScreensTests(TestCase):
    """Accueil, création en trois étapes et onglets d'une tontine."""

    def setUp(self):
        self.awa = User.objects.create_user("awa", password="x")
        self.yao = User.objects.create_user("yao", password="x")
        self.client.force_login(self.awa)

    def _launch(self, start, members=()):
        tontine = services.create_tontine(
            self.awa, name="Marché", contribution_amount=Decimal("5000"), start_date=start
        )
        for user in (self.yao, *members):
            services.join_by_code(user, tontine.invite_code)
        services.activate_tontine(tontine, self.awa)
        return tontine

    def test_creation_has_three_steps_and_one_form(self):
        page = self.client.get(reverse("tontine_create"))
        self.assertContains(page, "data-step>", count=3)
        self.assertContains(page, "<form class=\"wizard\"", count=1)
        self.assertContains(page, 'value="MENSUELLE" checked')

    def test_refused_creation_keeps_what_was_typed(self):
        page = self.client.post(reverse("tontine_create"), {
            "name": "Couturières", "contribution_amount": "0", "currency": "XOF", "frequency": "HEBDOMADAIRE",
        })
        self.assertContains(page, "Le montant doit être supérieur à zéro.")
        self.assertContains(page, "Couturières")
        self.assertContains(page, 'value="HEBDOMADAIRE" checked')

    def test_plan_limit_is_said_before_the_steps(self):
        for n in range(3):
            services.create_tontine(self.awa, name=f"T{n}", contribution_amount=Decimal("5000"))
        page = self.client.get(reverse("tontine_create"))
        self.assertContains(page, "Voir les formules")
        self.assertNotContains(page, "data-wizard")

    def test_home_says_how_late_and_draws_the_trail(self):
        today = timezone.localdate()
        self._launch(today - timedelta(days=3))
        self.assertContains(self.client.get(reverse("dashboard")), "En retard de 3 jours")
        self.client.force_login(self.yao)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Les tours jusqu'à ta cagnotte")
        self.assertContains(page, "Tour 2, le tien,")
        self.assertContains(page, "0/2")

    def test_trail_keeps_five_rounds_around_mine(self):
        others = [User.objects.create_user(f"m{n}", password="x") for n in range(7)]
        tontine = self._launch(timezone.localdate(), others)
        for user, first in ((self.awa, 1), (others[2], 3), (others[6], 5)):
            trail = home_data(user)["next_payout"].trail
            self.assertEqual([r.number for r in trail], list(range(first, first + 5)))
        self.assertEqual(tontine.rounds.count(), 9)

    def test_one_action_at_a_time_on_the_tontine_page(self):
        tontine = self._launch(timezone.localdate() + timedelta(days=5))
        url = reverse("tontine_detail", args=[tontine.pk])
        current = tontine.rounds.get(number=1)
        page = self.client.get(url)
        self.assertContains(page, "J'ai payé")
        self.assertContains(page, 'class="action-bar"', count=1)

        def pay(user):
            return services.record_contribution(
                current, user, services.get_participation(tontine, user),
                method="ESPECES", paid_on=timezone.localdate(),
            )

        services.confirm_contributions(self.awa, [pay(self.awa).pk])
        page = self.client.get(url)
        self.assertContains(page, "Relancer sur WhatsApp")
        self.assertContains(page, 'class="action-bar"', count=1)
        pay(self.yao)
        self.assertContains(self.client.get(url), "Confirmer 1 paiement")
        # Un simple membre ne voit ni la relance ni la confirmation.
        self.client.force_login(self.yao)
        self.assertNotContains(self.client.get(url), 'class="action-bar"')

    def test_only_a_successful_action_is_celebrated(self):
        """Le serveur marque les messages que static/js/motion.js anime."""
        tontine = self._launch(timezone.localdate() + timedelta(days=5))
        current = tontine.rounds.get(number=1)
        self.client.force_login(self.yao)
        add = reverse("contribution_add", args=[current.pk])
        data = {"participation": services.get_participation(tontine, self.yao).pk, "amount": "5000",
                "method": "ESPECES", "paid_on": timezone.localdate().isoformat()}
        self.assertNotContains(self.client.post(add, {**data, "amount": "0"}), "fx-")
        # Un paiement déclaré est « en attente », jamais montré comme confirmé.
        page = self.client.post(add, data, follow=True)
        self.assertContains(page, "fx-sent")
        self.assertNotContains(page, "fx-done")
        self.client.force_login(self.awa)
        paid = current.contributions.get()
        page = self.client.post(reverse("contribution_confirm", args=[paid.pk]), follow=True)
        self.assertContains(page, "fx-done")
