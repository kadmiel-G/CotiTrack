
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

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


class ProfileAndSettingsTests(TestCase):
    def setUp(self):
        from accounts.models import User

        self.user = User.objects.create_user(username="awa", email="awa@example.com", password="TestPassword123!")
        self.other = User.objects.create_user(username="bob", email="bob@example.com", password="TestPassword123!")
        self.client.login(username="awa", password="TestPassword123!")

    def test_pages_require_login(self):
        self.client.logout()
        for name in ("profile", "profile_edit", "settings"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response["Location"])

    def test_profile_shows_identity_and_plan(self):
        response = self.client.get(reverse("profile"))
        self.assertContains(response, "@awa")
        self.assertContains(response, "Mon abonnement")
        self.assertContains(response, "Ponctualité")

    def test_update_email(self):
        response = self.client.post(reverse("settings"), {"form": "email", "email": "  AWA.K@Example.com "})
        self.assertRedirects(response, reverse("settings"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "awa.k@example.com")

    def test_email_must_stay_unique(self):
        response = self.client.post(reverse("settings"), {"form": "email", "email": "BOB@example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Un autre compte utilise déjà cette adresse e-mail.")

    def _profile_data(self, **extra):
        data = {"first_name": "Awa", "last_name": "Kossou", "bio": "", "city": "Cotonou", "phone": "", "avatar": ""}
        data.update(extra)
        return data

    def test_update_profile_and_phone(self):
        response = self.client.post(reverse("profile_edit"), self._profile_data(phone="01 97 00 00 00", sms_opt_in="on"))
        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), "Awa Kossou")
        self.assertEqual(self.user.phone, "+2290197000000")
        self.assertTrue(self.user.sms_opt_in)
        self.assertFalse(self.user.phone_verified)
        self.assertContains(self.client.get(reverse("profile")), "+229 01 97 00 00 00")

    def test_phone_formats(self):
        from accounts.profile_utils import normalize_phone
        from django.core.exceptions import ValidationError

        self.assertEqual(normalize_phone("97000000"), "+2290197000000")  # ancien format à 8 chiffres
        self.assertEqual(normalize_phone("00229 01 97 00 00 00"), "+2290197000000")
        self.assertEqual(normalize_phone("+33 6 12 34 56 78"), "+33612345678")
        for bad in ("12", "+229 97 00 00 00", "abc"):
            with self.assertRaises(ValidationError):
                normalize_phone(bad)

    def test_sms_requires_phone_and_phone_is_unique(self):
        response = self.client.post(reverse("profile_edit"), self._profile_data(sms_opt_in="on"))
        self.assertContains(response, "Indique ton numéro pour recevoir les SMS.")
        self.other.phone = "+2290197000000"
        self.other.save()
        response = self.client.post(reverse("profile_edit"), self._profile_data(phone="0197000000"))
        self.assertContains(response, "Ce numéro est déjà utilisé par un autre compte.")

    def test_avatar_is_validated(self):
        import base64

        png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
        response = self.client.post(reverse("profile_edit"), self._profile_data(avatar=f"data:image/png;base64,{png}"))
        self.assertRedirects(response, reverse("profile"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar.startswith("data:image/png;base64,"))

        fake = base64.b64encode(b"<script>alert(1)</script>").decode()
        response = self.client.post(reverse("profile_edit"), self._profile_data(avatar=f"data:image/png;base64,{fake}"))
        self.assertContains(response, "ne correspond pas à une image")
        response = self.client.post(reverse("profile_edit"), self._profile_data(avatar="javascript:alert(1)"))
        self.assertContains(response, "Format de photo non pris en charge")

        response = self.client.post(reverse("profile_edit"), self._profile_data(remove_avatar="on"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "")

    def test_change_password_keeps_session(self):
        response = self.client.post(reverse("settings"), {
            "form": "password", "old_password": "TestPassword123!",
            "new_password1": "NouveauSecret456!", "new_password2": "NouveauSecret456!",
        })
        self.assertRedirects(response, reverse("settings"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NouveauSecret456!"))
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)  # toujours connecté

    def test_wrong_old_password_is_refused(self):
        response = self.client.post(reverse("settings"), {
            "form": "password", "old_password": "mauvais",
            "new_password1": "NouveauSecret456!", "new_password2": "NouveauSecret456!",
        })
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("TestPassword123!"))
