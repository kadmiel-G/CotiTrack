
from django.test import TestCase
from django.contrib.auth import get_user_model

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
        self.assert_has_splash(self.client.get("/"))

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
        self.assertContains(response, "Identifiant ou mot de passe incorrect")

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
        self.assertContains(response, "contacte l'administrateur")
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
