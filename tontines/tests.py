from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from . import services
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

    def test_cannot_join_after_launch(self):
        self.launch()
        with self.assertRaises(ValidationError):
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
        services.record_contribution(r1, self.org, self.part(self.org), method="ESPECES", paid_on=today)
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
        self.assertIn("30000", log.message)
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
        self.assertRedirects(resp, reverse("round_detail", args=[round1.pk]))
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


class RedesignViewTests(Fixture):
    def test_list_filters_and_search(self):
        services.create_tontine(
            self.org, name="Épargne Noël", contribution_amount=Decimal("2000"),
            frequency=Tontine.Frequency.WEEKLY, start_date=timezone.localdate(),
        )
        self.launch()
        self.client.force_login(self.org)
        resp = self.client.get(reverse("tontine_list"), {"filtre": "actives"})
        self.assertEqual([t.name for t in resp.context["tontines"]], ["Tontine du marché"])
        self.assertEqual(resp.context["tontines"][0].members_count, 3)
        resp = self.client.get(reverse("tontine_list"), {"filtre": "brouillons"})
        self.assertEqual([t.name for t in resp.context["tontines"]], ["Épargne Noël"])
        resp = self.client.get(reverse("tontine_list"), {"q": "noël"})
        self.assertEqual([t.name for t in resp.context["tontines"]], ["Épargne Noël"])
        resp = self.client.get(reverse("tontine_list"), {"filtre": "inconnu"})
        self.assertEqual(resp.context["current"], "toutes")
        # Bob ne voit que la tontine dont il est membre.
        self.client.force_login(self.bob)
        resp = self.client.get(reverse("tontine_list"))
        self.assertEqual([t.name for t in resp.context["tontines"]], ["Tontine du marché"])

    def test_dashboard_shows_late_hero_and_menu(self):
        self.launch()
        self.client.force_login(self.bob)
        resp = self.client.get(reverse("dashboard"))
        self.assertContains(resp, "En retard")
        self.assertContains(resp, 'id="menu"')
        for label in ("Tableau de bord", "Créer une tontine", "Abonnement", "Paramètres", "Profil"):
            self.assertContains(resp, label)

    def test_dashboard_next_contribution(self):
        r1 = self.launch()
        services.record_contribution(r1, self.bob, self.part(self.bob), method="ESPECES", paid_on=timezone.localdate())
        data = services.dashboard_data(self.bob)
        self.assertEqual(data["my_late"], [])
        nxt = data["my_next"]
        if nxt is not None:  # tour suivant ouvert : c'est lui la prochaine cotisation
            self.assertGreaterEqual(nxt.days_left, 0)
            self.assertNotEqual(nxt.pk, r1.pk)

    def test_pages_render(self):
        self.client.force_login(self.org)
        for name in ("tontine_create", "tontine_join", "plans", "subscription", "profile", "profile_edit", "settings"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
