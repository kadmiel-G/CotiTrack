"""Inscription et connexion avec Google et Apple. Seuls les appels réseau sont simulés."""
import json
import time
from contextlib import contextmanager
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import jwt
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.apple.client import AppleOAuth2Client
from allauth.socialaccount.providers.apple.views import AppleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from . import recovery
from .models import RecoveryCode

User = get_user_model()

EC_KEY = ec.generate_private_key(ec.SECP256R1())
PEM = EC_KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()

PROVIDERS = {
    "google": {
        "APPS": [{"client_id": "google-id", "secret": "s", "key": ""}],
        "SCOPE": ["profile", "email"], "OAUTH_PKCE_ENABLED": True,
    },
    "apple": {"APPS": [{
        "client_id": "com.cotitrack.web", "secret": "KEYID", "key": "TEAMID",
        "settings": {"certificate_key": PEM},
    }]},
}


@override_settings(SOCIALACCOUNT_PROVIDERS=PROVIDERS)
class SocialTestCase(TestCase):
    def start(self, provider, next_url=""):
        """Appuie sur le bouton ; renvoie les paramètres envoyés à Google ou Apple."""
        response = self.client.post(f"/connexion/{provider}/", {"next": next_url})
        self.assertEqual(response.status_code, 302)
        return response["Location"], {k: v[0] for k, v in parse_qs(urlsplit(response["Location"]).query).items()}

    def google(self, next_url="", follow=False, **claims):
        _, params = self.start("google", next_url)
        now = int(time.time())
        data = {
            "iss": "https://accounts.google.com", "aud": "google-id", "iat": now, "exp": now + 600,
            "sub": "g-1", "email": "awa@gmail.com", "email_verified": True,
            "given_name": "Awa", "family_name": "Koffi", **claims,
        }
        token = {"access_token": "a", "id_token": jwt.encode(data, "x" * 32, algorithm="HS256")}
        with mock.patch.object(OAuth2Client, "get_access_token", return_value=token):
            return self.client.get(
                "/connexion/google/retour/", {"code": "c", "state": params["state"]}, follow=follow
            )

    @contextmanager
    def apple_claims(self, **claims):
        data = {"sub": "a-1", "email": "awa@gmail.com", "email_verified": "true", **claims}
        with (
            mock.patch.object(AppleOAuth2Client, "get_access_token", return_value={"access_token": "a", "id_token": "t"}),
            mock.patch.object(AppleOAuth2Adapter, "get_verified_identity_data", return_value=data),
        ):
            yield

    def apple(self, name=None, **claims):
        _, params = self.start("apple")
        with self.apple_claims(**claims):
            body = {"code": "c", "state": params["state"], "id_token": "t"}
            if name:
                body["user"] = json.dumps({"name": name})
            back = self.client.post("/connexion/apple/retour/", body)
            return self.client.get(back["Location"])

    def user_id(self):
        return int(self.client.session.get("_auth_user_id", 0))


class ButtonTests(SocialTestCase):
    def test_buttons_keep_the_invitation(self):
        for page in ("/inscription/", "/connexion/"):
            response = self.client.get(page + "?next=/tontines/rejoindre/")
            self.assertContains(response, "Continuer avec Google")
            self.assertContains(response, "Continuer avec Apple")
            self.assertContains(response, 'name="next" value="/tontines/rejoindre/"')

    @override_settings(SOCIALACCOUNT_PROVIDERS={})
    def test_nothing_without_keys(self):
        response = self.client.get("/inscription/")
        self.assertNotContains(response, "Continuer avec")
        self.assertNotContains(response, "ou avec un mot de passe")
        self.assertEqual(self.client.post("/connexion/google/").status_code, 404)

    def test_google_hidden_in_facebook_browser(self):
        response = self.client.get("/inscription/", HTTP_USER_AGENT="Mozilla/5.0 [FBAN/FB4A;FBAV/440.0]")
        self.assertNotContains(response, "Continuer avec Google")
        self.assertContains(response, "Continuer avec Apple")

    def test_addresses_sent_to_google_and_apple(self):
        url, params = self.start("google")
        self.assertTrue(url.startswith("https://accounts.google.com/"))
        self.assertEqual(params["redirect_uri"], "http://testserver/connexion/google/retour/")
        self.assertEqual(set(params["scope"].split()), {"profile", "email"})
        self.assertIn("code_challenge", params)
        url, params = self.start("apple")
        self.assertTrue(url.startswith("https://appleid.apple.com/"))
        self.assertEqual(params["redirect_uri"], "http://testserver/connexion/apple/retour/")
        self.assertEqual(params["response_mode"], "form_post")

    def test_apple_client_secret_is_signed_with_our_key(self):
        from allauth.core.context import request_context
        from django.test import RequestFactory

        request = RequestFactory().get("/")
        with request_context(request):
            client = AppleOAuth2Client(request, "com.cotitrack.web", "KEYID", "POST", "u", "c")
            secret = client.generate_client_secret()
        claims = jwt.decode(secret, EC_KEY.public_key(), algorithms=["ES256"], audience="https://appleid.apple.com")
        self.assertEqual((claims["iss"], claims["sub"]), ("TEAMID", "com.cotitrack.web"))
        self.assertEqual(jwt.get_unverified_header(secret)["kid"], "KEYID")


class NewAccountTests(SocialTestCase):
    def test_google_creates_account(self):
        response = self.google()
        self.assertRedirects(response, "/tableau-de-bord/", fetch_redirect_response=False)
        user = User.objects.get()
        self.assertEqual(
            (user.username, user.display_name, user.email, user.role),
            ("Awa_Koffi", "Awa Koffi", "awa@gmail.com", User.Role.MEMBER),
        )
        self.assertEqual(self.user_id(), user.pk)
        self.assertFalse(user.is_guest)
        self.assertAlmostEqual(self.client.session.get_expiry_age(), 48 * 3600, delta=60)
        self.assertContains(self.client.get("/tableau-de-bord/"), "Awa")

    def test_second_login_finds_the_same_account(self):
        self.google()
        self.client.logout()
        self.google(email="nouvelle@gmail.com")
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(self.user_id(), User.objects.get().pk)

    def test_same_name_gets_a_number(self):
        User.objects.create_user(username="awa_koffi")
        self.google()
        self.assertTrue(User.objects.filter(username="Awa_Koffi_2").exists())

    def test_goes_back_to_invitation_but_never_to_another_site(self):
        self.assertRedirects(
            self.google(next_url="/tontines/rejoindre/"), "/tontines/rejoindre/", fetch_redirect_response=False
        )
        self.client.logout()
        self.assertRedirects(
            self.google(next_url="https://pirate.example/"), "/tableau-de-bord/", fetch_redirect_response=False
        )

    def test_unverified_email_is_not_kept(self):
        User.objects.create_user(username="awa", email="awa@gmail.com", password="Soleil-2026!")
        self.google(email_verified=False)
        self.assertEqual(User.objects.get(username="Awa_Koffi").email, "")

    def test_apple_with_name(self):
        self.assertRedirects(
            self.apple(name={"firstName": "Awa", "lastName": "Koffi"}), "/tableau-de-bord/",
            fetch_redirect_response=False,
        )
        self.assertEqual(User.objects.get().username, "Awa_Koffi")

    def test_apple_without_name_asks_for_it(self):
        self.assertRedirects(self.apple(), "/inscription/nom/")
        self.assertEqual(User.objects.count(), 0)
        self.assertContains(self.client.post("/inscription/nom/", {"name": "\U0001f338"}), "au moins une lettre")
        response = self.client.post("/inscription/nom/", {"name": "Maman Rachidath"})
        self.assertRedirects(response, "/tableau-de-bord/", fetch_redirect_response=False)
        user = User.objects.get()
        self.assertEqual((user.username, user.display_name), ("Maman_Rachidath", "Maman Rachidath"))
        self.assertEqual(self.user_id(), user.pk)
        self.assertEqual(SocialAccount.objects.get().user, user)

    def test_google_then_apple_same_person(self):
        self.google()
        self.client.logout()
        self.apple()
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SocialAccount.objects.count(), 2)


class ExistingAccountTests(SocialTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="awa", email="awa@gmail.com", password="Soleil-2026!")

    def test_asks_password_before_linking(self):
        self.assertRedirects(self.google(next_url="/tontines/rejoindre/"), "/connexion/relier/")
        self.assertEqual(self.user_id(), 0)
        self.assertContains(self.client.post("/connexion/relier/", {"password": "faux"}), "Mot de passe incorrect")
        self.assertFalse(SocialAccount.objects.exists())
        response = self.client.post("/connexion/relier/", {"password": "Soleil-2026!"})
        self.assertRedirects(response, "/tontines/rejoindre/", fetch_redirect_response=False)
        self.assertEqual(self.user_id(), self.user.pk)
        self.client.logout()
        self.google()
        self.assertEqual(self.user_id(), self.user.pk)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Soleil-2026!"))

    def test_five_tries(self):
        self.google()
        for _ in range(5):
            response = self.client.post("/connexion/relier/", {"password": "faux"})
        self.assertRedirects(response, "/connexion/")
        self.client.post("/connexion/relier/", {"password": "Soleil-2026!"})
        self.assertEqual(self.user_id(), 0)

    def test_same_limit_as_the_login_page(self):
        for _ in range(8):
            self.client.post("/connexion/", {"username": "awa", "password": "faux"})
        self.google()
        response = self.client.post("/connexion/relier/", {"password": "Soleil-2026!"})
        self.assertContains(response, "Trop d&#x27;essais")
        self.assertEqual(self.user_id(), 0)

    def test_forgotten_password_removes_the_old_one_and_its_sessions(self):
        recovery.create_code(self.user)
        other_phone = self.client_class()
        other_phone.force_login(self.user)
        self.google()
        self.assertContains(self.client.get("/connexion/relier/"), "Continuer sans mot de passe")
        self.client.post("/connexion/relier/", {"forgot": "1"})
        self.assertEqual(self.user_id(), self.user.pk)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        self.assertFalse(RecoveryCode.objects.exists())
        self.assertEqual(self.client.get("/tableau-de-bord/").status_code, 200)
        self.assertEqual(other_phone.get("/tableau-de-bord/").status_code, 302)

    def test_no_shortcut_for_staff_or_foreign_mailbox(self):
        User.objects.filter(pk=self.user.pk).update(is_staff=True)
        self.google()
        self.assertNotContains(self.client.get("/connexion/relier/"), "Continuer sans mot de passe")
        self.client.post("/connexion/relier/", {"forgot": "1"})
        self.assertEqual(self.user_id(), 0)
        User.objects.filter(pk=self.user.pk).update(is_staff=False, email="awa@entreprise.bj")
        self.google(email="awa@entreprise.bj")
        self.client.post("/connexion/relier/", {"forgot": "1"})
        self.assertEqual(self.user_id(), 0)

    def test_link_page_needs_a_pending_login(self):
        self.assertRedirects(self.client.get("/connexion/relier/"), "/connexion/")
        self.assertRedirects(self.client.get("/inscription/nom/"), "/connexion/")


class FailureTests(SocialTestCase):
    def test_cancelled(self):
        _, params = self.start("google", "/tontines/rejoindre/")
        response = self.client.get(
            "/connexion/google/retour/", {"error": "access_denied", "state": params["state"]}, follow=True
        )
        self.assertContains(response, "Connexion avec Google annulée")
        self.assertEqual(response.redirect_chain[-1][0], "/connexion/?next=%2Ftontines%2Frejoindre%2F")

    def test_forged_state(self):
        response = self.client.get("/connexion/google/retour/", {"code": "c", "state": "faux"}, follow=True)
        self.assertContains(response, "pas abouti")
        self.assertEqual(User.objects.count(), 0)

    def test_token_for_another_app(self):
        self.assertContains(self.google(aud="autre-app", follow=True), "pas abouti")
        self.assertEqual(User.objects.count(), 0)

    def test_disabled_account(self):
        self.google()
        self.client.logout()
        User.objects.update(is_active=False)
        self.assertContains(self.google(follow=True), "Ce compte est désactivé")
        self.assertEqual(self.user_id(), 0)

    def test_direct_visit_shows_a_button(self):
        self.assertContains(self.client.get("/connexion/google/"), "Continuer avec Google")
