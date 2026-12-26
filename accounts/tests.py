import json
import re
from datetime import timedelta

from django.conf import settings
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone

from . import recovery, throttle
from .models import LoginAttempt
from .permissions import is_member, is_collector, is_admin, is_auditor


User = get_user_model()


class RolePermissionTests(TestCase):
    def create_user_with_role(self, role):
        return User.objects.create_user(
            username=f"user_{role.lower()}",
            password="TestPassword123!",
            role=role,
        )

    def test_member_role(self):
        user = self.create_user_with_role(User.Role.MEMBER)
        self.assertTrue(is_member(user))
        self.assertFalse(is_collector(user))
        self.assertFalse(is_admin(user))
        self.assertFalse(is_auditor(user))

    def test_collector_role(self):
        user = self.create_user_with_role(User.Role.COLLECTOR)
        self.assertTrue(is_collector(user))
        self.assertFalse(is_member(user))
        self.assertFalse(is_admin(user))
        self.assertFalse(is_auditor(user))

    def test_admin_role(self):
        user = self.create_user_with_role(User.Role.ADMIN)
        self.assertTrue(is_admin(user))
        self.assertFalse(is_member(user))
        self.assertFalse(is_collector(user))
        self.assertFalse(is_auditor(user))

    def test_auditor_role(self):
        user = self.create_user_with_role(User.Role.AUDITOR)
        self.assertTrue(is_auditor(user))
        self.assertFalse(is_member(user))
        self.assertFalse(is_collector(user))
        self.assertFalse(is_admin(user))

    def test_anonymous_user_has_no_role(self):
        from django.contrib.auth.models import AnonymousUser

        user = AnonymousUser()
        self.assertFalse(is_member(user))
        self.assertFalse(is_collector(user))
        self.assertFalse(is_admin(user))
        self.assertFalse(is_auditor(user))


class SplashScreenTests(TestCase):
    """L'animation d'ouverture est présente sur les pages d'entrée de l'app."""

    def assert_has_splash(self, response):
        self.assertContains(response, 'id="ct-splash"')
        self.assertContains(response, "js/splash.js")
        self.assertContains(response, "css/splash.css")

    def test_home_page(self):
        self.assert_has_splash(self.client.get("/decouvrir/"))

    def test_login_and_signup_pages(self):
        self.assert_has_splash(self.client.get("/connexion/"))
        self.assert_has_splash(self.client.get("/inscription/"))

    def test_dashboard(self):
        user = User.objects.create_user(username="splash", password="TestPassword123!")
        self.client.force_login(user)
        self.assert_has_splash(self.client.get("/tableau-de-bord/"))


from django.core import mail
from django.test import override_settings


class LoginAndRecoveryTests(TestCase):
    """Rester connecté, connexion par e-mail, mot de passe oublié."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="kadi", email="kadi@exemple.test", password="TestPassword123!"
        )

    def login(self, ident, remember=True):
        data = {"username": ident, "password": "TestPassword123!"}
        if remember:
            data["remember"] = "1"
        return self.client.post("/connexion/", data)

    def test_login_with_username(self):
        self.assertRedirects(self.login("kadi"), "/tableau-de-bord/", fetch_redirect_response=False)

    def test_login_with_email_any_case(self):
        response = self.login("  KADI@exemple.test ")
        self.assertRedirects(response, "/tableau-de-bord/", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_wrong_password_with_email(self):
        response = self.client.post("/connexion/", {"username": "kadi@exemple.test", "password": "mauvais"})
        self.assertContains(response, "Nom ou mot de passe incorrect")

    def test_remember_me_keeps_session(self):
        self.login("kadi", remember=True)
        self.assertAlmostEqual(self.client.session.get_expiry_age(), 48 * 3600, delta=60)

    def test_remember_me_does_not_extend_past_48_hours(self):
        from datetime import timedelta
        from unittest import mock
        from django.utils import timezone

        self.login("kadi", remember=True)
        later = timezone.now() + timedelta(hours=47)
        with mock.patch("django.utils.timezone.now", return_value=later):
            # Même en utilisant l'app, il ne reste qu'environ 1 heure.
            self.assertLess(self.client.session.get_expiry_age(), 2 * 3600)
        self.assertLessEqual(self.client.session.get_expiry_age(modification=timezone.now()), 48 * 3600)
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_without_remember_session_ends_with_browser(self):
        self.login("kadi", remember=False)
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_signup_remember_me(self):
        self.client.post("/inscription/", {
            "username": "nouveau", "email": "nouveau@exemple.test",
            "password1": "Tontine-2026!", "password2": "Tontine-2026!", "remember": "1",
        })
        self.assertIn("_auth_user_id", self.client.session)
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_login_page_has_recovery_links(self):
        response = self.client.get("/connexion/")
        self.assertContains(response, "Rester connecté 48 h sur cet appareil")
        self.assertContains(response, "/mot-de-passe-oublie/")

    @override_settings(EMAIL_ENABLED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_email_reminds_username(self):
        response = self.client.post("/mot-de-passe-oublie/", {"email": "kadi@exemple.test"})
        self.assertRedirects(response, "/mot-de-passe-oublie/envoye/", fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn("Ton nom d'utilisateur : kadi", body)
        link = next(line for line in body.splitlines() if "/reinitialiser/" in line)
        path = link.split("://", 1)[1].split("/", 1)[1]
        # Le lien mène au formulaire, puis le nouveau mot de passe fonctionne.
        page = self.client.get("/" + path, follow=True)
        self.assertContains(page, "Nouveau mot de passe")
        done = self.client.post(page.redirect_chain[-1][0], {
            "new_password1": "Nouveau-mdp-2026", "new_password2": "Nouveau-mdp-2026",
        })
        self.assertRedirects(done, "/reinitialiser/termine/", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Nouveau-mdp-2026"))

    @override_settings(EMAIL_ENABLED=False)
    def test_password_reset_without_email_explains_what_to_do(self):
        response = self.client.post("/mot-de-passe-oublie/", {"email": "kadi@exemple.test"})
        self.assertContains(response, "Contacte l'administrateur")
        self.assertEqual(len(mail.outbox), 0)


class SignUpNameTests(TestCase):
    """Un nom tapé librement, un e-mail facultatif."""

    def signup(self, name, **extra):
        return self.client.post("/inscription/", {
            "username": name, "password1": "Soleil-2026!", "password2": "Soleil-2026!", **extra,
        })

    def test_name_with_spaces_becomes_identifier(self):
        self.signup("Maman Rachidath")
        user = User.objects.get()
        self.assertEqual((user.username, user.display_name, user.email), ("Maman_Rachidath", "Maman Rachidath", ""))
        self.client.logout()
        self.client.post("/connexion/", {"username": "maman rachidath", "password": "Soleil-2026!"})
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_phone_number_is_refused_as_a_name(self):
        for name in ("0197451230", "+229 01 97 45 12 30", "Maman 01-97-45-12-30"):
            self.assertContains(self.signup(name), "Tout ton groupe verrait ce numéro")
        self.signup("affou229")
        self.assertEqual(User.objects.get().username, "affou229")

    def test_password_like_the_name_is_explained_under_the_password(self):
        page = self.client.post("/inscription/", {
            "username": "Maman Rachidath", "password1": "rachidath44", "password2": "rachidath44",
        })
        self.assertIn("ressemble trop à ton nom", page.context["form"].errors["password1"][0])
        self.assertNotIn("password2", page.context["form"].errors)

    def test_same_name_gets_a_number(self):
        self.signup("Maman Rachidath")
        self.client.logout()
        response = self.client.post("/inscription/", {
            "username": "Maman Rachidath", "password1": "Soleil-2026!", "password2": "Soleil-2026!",
        }, follow=True)
        self.assertContains(response, "ton identifiant est Maman_Rachidath_2")

    def test_taken_identifier_gets_a_suggestion(self):
        User.objects.create_user(username="reine")
        self.assertContains(self.signup("Reine"), "Reine_2")

    def test_two_accounts_without_email(self):
        self.signup("un")
        self.client.logout()
        self.signup("deux")
        self.assertEqual(User.objects.filter(email="").count(), 2)

    def login(self, name, password):
        self.client.logout()
        return self.client.post("/connexion/", {"username": name, "password": password})

    def assertLoggedInAs(self, user):
        self.assertEqual(self.client.session.get("_auth_user_id"), str(user.pk))

    def test_second_person_with_the_same_name_can_log_in(self):
        first = User.objects.create_user("Maman_Rachidath", first_name="Maman Rachidath", password="Autre-2026!")
        self.signup("Maman Rachidath")
        second = User.objects.get(username="Maman_Rachidath_2")
        self.login("maman rachidath ", "Soleil-2026!")
        self.assertLoggedInAs(second)
        self.login("Maman Rachidath", "Autre-2026!")
        self.assertLoggedInAs(first)

    def test_member_added_without_account_does_not_hide_the_real_one(self):
        guest = User(username="Tata_Reine", first_name="Tata Reine")
        guest.set_unusable_password()
        guest.save()
        self.signup("Tata Reine")
        self.login("Tata Reine", "Soleil-2026!")
        self.assertLoggedInAs(User.objects.get(username="Tata_Reine_2"))

    def test_login_with_the_name_shown_in_the_app(self):
        user = User.objects.create_user("rosine", password="Soleil-2026!")
        self.client.force_login(user)
        self.client.post("/profil/", {"first_name": "Maman Rosine"})
        for name in ("maman rosine", "Maman  Rosine", "rosine"):
            self.login(name, "Soleil-2026!")
            self.assertLoggedInAs(user)
        self.assertContains(self.login("Maman Rosine", "faux"), "incorrect")

    def test_recovery_code_with_the_name_shown_in_the_app(self):
        user = User.objects.create_user("rosine", first_name="Maman Rosine", password="Soleil-2026!")
        code = recovery.create_code(user)
        self.assertEqual(recovery.find_user("Maman Rosine", code), user)

    def test_same_name_and_same_password_never_opens_someone_else(self):
        first = User.objects.create_user("Maman_Awa", first_name="Maman Awa", password="Soleil-2026!")
        self.signup("Maman Awa")
        self.login("Maman Awa", "Soleil-2026!")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.login("Maman_Awa", "Soleil-2026!")
        self.assertLoggedInAs(first)

    def test_inactive_account_stays_closed(self):
        User.objects.create_user("x1", first_name="Awa Sow", password="Soleil-2026!", is_active=False)
        self.login("Awa Sow", "Soleil-2026!")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_page_can_show_the_password(self):
        self.assertContains(self.client.get("/connexion/"), "data-show-passwords")

    def test_emoji_only_refused(self):
        self.assertContains(self.signup("\U0001f338"), "au moins une lettre")

    def test_guest_account_cannot_log_in(self):
        guest = User(username="leontine")
        guest.set_unusable_password()
        guest.save()
        for password in ("", "!", guest.password):
            self.client.post("/connexion/", {"username": "leontine", "password": password})
            self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(EMAIL_ENABLED=False, SUPPORT_WHATSAPP="2290197000000")
    def test_support_link(self):
        self.assertContains(self.client.get("/mot-de-passe-oublie/"), "https://wa.me/2290197000000")


class RecoveryCodeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="Maman_Rachidath", password="Soleil-2026!")
        self.code = recovery.create_code(self.user)

    def recover(self, **changes):
        return self.client.post("/mot-de-passe-oublie/code/", {
            "identifier": "maman rachidath", "code": self.code.lower().replace("-", " "),
            "password1": "Marche-Dantokpa-9", "password2": "Marche-Dantokpa-9", **changes,
        })

    def test_signup_without_email_shows_the_code_then_continues(self):
        response = self.client.post("/inscription/?next=/tontines/nouvelle/", {
            "username": "Reine", "password1": "Soleil-2026!", "password2": "Soleil-2026!",
        })
        # Ensuite vient le choix du visage, puis la page demandée au départ.
        self.assertContains(self.client.get(response.context["target"]), 'href="/tontines/nouvelle/">Plus tard')
        code = response.context["code"]
        self.assertContains(response, code)
        self.assertEqual(recovery.find_user("Reine", code).username, "Reine")

    @override_settings(EMAIL_ENABLED=True)
    def test_signup_with_email_is_not_interrupted(self):
        response = self.client.post("/inscription/", {
            "username": "Reine", "email": "reine@exemple.test",
            "password1": "Soleil-2026!", "password2": "Soleil-2026!",
        })
        # Pas de code de secours : seulement le choix du visage.
        self.assertRedirects(response, "/portrait/?bienvenue=1&next=%2Ftableau-de-bord%2F")

    def test_recover_changes_password_and_code(self):
        response = self.recover()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Marche-Dantokpa-9"))
        self.assertIn("_auth_user_id", self.client.session)
        self.assertNotEqual(response.context["code"], self.code)
        # L'ancien code ne sert plus.
        self.client.logout()
        self.assertContains(self.recover(), "code de secours incorrect")

    def test_wrong_code_and_unknown_name_get_the_same_answer(self):
        for changes in ({"code": "AAAA-BBBB-CCCC"}, {"identifier": "personne"}):
            self.assertContains(self.recover(**changes), "Nom ou code de secours incorrect")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Soleil-2026!"))

    def test_weak_password_keeps_the_code(self):
        self.recover(password1="12345678", password2="12345678")
        self.assertIsNotNone(recovery.find_user("Maman_Rachidath", self.code))

    def test_never_for_an_administrator(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        self.assertContains(self.recover(), "code de secours incorrect")

    def test_code_attempts_are_limited(self):
        for _ in range(throttle.LIMIT_PAIR):
            self.recover(code="AAAA-BBBB-CCCC")
        self.assertContains(self.recover(), "Trop d&#x27;essais")

    def test_new_code_needs_the_password(self):
        self.client.force_login(self.user)
        page = self.client.post("/compte/code-de-secours/", {"password": "faux"})
        self.assertContains(page, "Mot de passe incorrect")
        page = self.client.post("/compte/code-de-secours/", {"password": "Soleil-2026!"})
        self.assertIsNone(recovery.find_user("Maman_Rachidath", self.code))
        self.assertIsNotNone(recovery.find_user("Maman_Rachidath", page.context["code"]))

    def test_dashboard_reminder_only_without_code(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get("/tableau-de-bord/"), "Protège ton compte")
        self.user.recovery_code.delete()
        self.assertContains(self.client.get("/tableau-de-bord/"), "Protège ton compte")


class ThrottleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="awa", password="Soleil-2026!")

    def login(self, password="faux", ip="1.1.1.1", name="awa", url="/connexion/"):
        return self.client.post(url, {"username": name, "password": password}, HTTP_CF_CONNECTING_IP=ip)

    def test_blocked_after_too_many_attempts_even_with_the_right_password(self):
        for _ in range(throttle.LIMIT_PAIR):
            self.assertContains(self.login(), "incorrect")
        self.assertContains(self.login("Soleil-2026!"), "Trop d&#x27;essais")
        self.assertNotIn("_auth_user_id", self.client.session)
        # Une autre personne, sur un autre réseau, n'est pas gênée.
        self.login("Soleil-2026!", ip="2.2.2.2")
        self.assertIn("_auth_user_id", self.client.session)

    def test_admin_login_is_limited_too(self):
        User.objects.create_superuser(username="chef", password="Soleil-2026!")
        for _ in range(throttle.LIMIT_PAIR):
            self.login(name="chef", url="/admin/login/")
        self.login("Soleil-2026!", name="chef", url="/admin/login/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_success_resets_and_window_expires(self):
        for _ in range(throttle.LIMIT_PAIR - 1):
            self.login()
        self.login("Soleil-2026!")
        self.assertFalse(LoginAttempt.objects.filter(count__gte=throttle.LIMIT_PAIR).exists())
        self.client.logout()
        for _ in range(throttle.LIMIT_PAIR + 1):
            self.login()
        LoginAttempt.objects.update(started_at=timezone.now() - timedelta(minutes=16))
        self.login("Soleil-2026!")
        self.assertIn("_auth_user_id", self.client.session)

    def test_same_keys_as_the_api(self):
        # Valeur vérifiée aussi dans backend/src/auth/auth.controller.spec.ts.
        self.login()
        self.assertTrue(LoginAttempt.objects.filter(key="0f79d64c1f6c38b7d28cf53e1d9ff8a2d852b1dbf57e0033ae9d3ba294d1c056").exists())


class AdminPasswordLinkTests(TestCase):
    def test_superuser_link_works_once(self):
        member = User.objects.create_user(username="reine", password="Soleil-2026!")
        boss = User.objects.create_superuser(username="chef", password="x")
        self.client.force_login(boss)
        page = self.client.post("/admin/accounts/user/", {
            "action": "password_link", "_selected_action": [member.pk],
        }, follow=True)
        link = re.search(r"/reinitialiser/[^\s<]+", page.content.decode()).group()
        self.client.logout()
        self.assertContains(self.client.get(link, follow=True), "Nouveau mot de passe")
        member.set_password("autre")
        member.save()
        self.client.logout()
        self.assertContains(self.client.get(link, follow=True), "Lien expiré")


class MenuTests(TestCase):
    """Menu, profil, paramètres et aide."""

    def setUp(self):
        self.user = User.objects.create_user("rosine", password="TestPassword123!")
        self.client.force_login(self.user)

    def post_settings(self, action, **data):
        return self.client.post("/parametres/", {"action": action, **data})

    def test_logout_only_lives_in_the_menu(self):
        page = self.client.get("/tableau-de-bord/").content.decode()
        self.assertEqual(page.count("Se déconnecter"), 1)
        self.assertGreater(page.index("Se déconnecter"), page.index('id="menu"'))
        for url in ("/profil/", "/portrait/", "/parametres/", "/abonnement/", "/aide/"):
            self.assertIn(f'href="{url}"', page)
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertNotIn("Espace entreprise", page)
        self.assertNotIn("Administration", page)

    def test_pages_need_a_login(self):
        self.client.logout()
        for url in ("/profil/", "/parametres/", "/aide/"):
            self.assertRedirects(self.client.get(url), f"/connexion/?next={url}")

    def test_name_changes_but_not_the_login(self):
        self.client.post("/profil/", {"first_name": "  Maman   Rosine ", "username": "autre"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.display_name, "Maman Rosine")
        self.assertEqual(self.user.username, "rosine")
        self.assertContains(self.client.post("/profil/", {"first_name": "!!"}), "au moins une lettre")

    def test_email_needs_the_password_and_must_be_free(self):
        User.objects.create_user("autre", email="pris@example.com")
        wrong = {"email-email": "moi@example.com", "email-password": "faux"}
        self.assertContains(self.post_settings("email", **wrong), "Mot de passe incorrect")
        taken = {"email-email": "PRIS@example.com", "email-password": "TestPassword123!"}
        self.assertContains(self.post_settings("email", **taken), "utilise déjà cette adresse")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "")
        self.post_settings("email", **{"email-email": "Moi@example.com", "email-password": "TestPassword123!"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "moi@example.com")

    def test_password_change_keeps_this_device_only(self):
        other = self.client_class()
        other.force_login(self.user)
        new = {"new_password1": "MangueBleue2026", "new_password2": "MangueBleue2026"}
        self.assertContains(self.post_settings("password", old_password="faux", **new), "Mot de passe incorrect")
        self.assertRedirects(self.post_settings("password", old_password="TestPassword123!", **new), "/parametres/")
        self.assertEqual(self.client.get("/parametres/").status_code, 200)
        self.assertEqual(other.get("/parametres/").status_code, 302)

    def test_password_guesses_are_limited(self):
        for _ in range(throttle.LIMIT_PAIR + 1):
            page = self.post_settings("password", old_password="faux", new_password1="x", new_password2="x")
        self.assertContains(page, throttle.TOO_MANY, html=True)


class OpeningTests(TestCase):
    """Après l'animation d'ouverture : l'inscription, ou mon espace."""

    def test_visitor_goes_to_signup_and_can_still_discover(self):
        self.assertRedirects(self.client.get("/"), "/inscription/")
        self.assertContains(self.client.get("/inscription/"), 'href="/decouvrir/"')
        self.assertContains(self.client.get("/decouvrir/"), "tes projets avancent")

    def test_signed_in_goes_to_own_space_never_to_subscription(self):
        self.client.force_login(User.objects.create_user("awa", password="x"))
        for url in ("/", "/decouvrir/"):
            self.assertRedirects(self.client.get(url), "/tableau-de-bord/")

    def test_logout_leads_to_login(self):
        self.client.force_login(User.objects.create_user("awa", password="x"))
        self.assertRedirects(self.client.post("/deconnexion/"), "/connexion/")

    def test_shortcut_starts_at_the_entrance(self):
        manifest = json.loads((settings.BASE_DIR / "static/app.webmanifest").read_text())
        self.assertEqual(manifest["start_url"], "/")
        for icon in manifest["icons"]:
            self.assertTrue((settings.BASE_DIR / icon["src"].lstrip("/")).exists())
