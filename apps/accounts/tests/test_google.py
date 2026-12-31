"""Google sign-in, with only the HTTP exchange with Google replaced.

State, PKCE and ID token checks are allauth's real code.
"""

import time
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from allauth.socialaccount.models import SocialAccount
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import Role

from .utils import PASSWORD, AccountTestCase, make_user

CLIENT_ID = "test-client-id"
PROVIDERS = {
    "google": {
        "SCOPE": ["openid", "profile", "email"],
        "OAUTH_PKCE_ENABLED": True,
        "APPS": [{"client_id": CLIENT_ID, "secret": "test-secret", "key": ""}],
    }
}
LOGIN = "/accounts/login/"
LINK = "/accounts/google/link/"


@override_settings(GOOGLE_ENABLED=True, SOCIALACCOUNT_PROVIDERS=PROVIDERS)
class GoogleTests(AccountTestCase):
    def start(self):
        """Press the button and return the parameters sent to Google."""
        response = self.client.post(reverse("google_login") + "?process=login")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.url).netloc, "accounts.google.com")
        return {k: v[0] for k, v in parse_qs(urlsplit(response.url).query).items()}

    def google(self, state=None, **claims):
        """Return from Google as the given person."""
        state = state or self.start()["state"]
        id_token = jwt.encode(
            {
                "iss": "https://accounts.google.com",
                "aud": CLIENT_ID,
                "sub": "google-123",
                "email": "user@example.com",
                "email_verified": True,
                "name": "Grace Google",
                "given_name": "Grace",
                "family_name": "Google",
                "exp": int(time.time()) + 600,
                **claims,
            },
            "k" * 32,
        )
        self.token_requests = []

        def request(method, url, data=None, **kwargs):
            self.token_requests.append(data)
            return SimpleNamespace(
                status_code=200,
                headers={"content-type": "application/json"},
                json=lambda: {"access_token": "token", "id_token": id_token},
            )

        with patch(
            "apps.accounts.adapters.SocialAccountAdapter.get_requests_session",
            return_value=nullcontext(SimpleNamespace(request=request)),
        ):
            return self.client.get(
                reverse("google_callback"), {"code": "abc", "state": state}
            )

    def test_button_posts_to_google_with_state_and_pkce(self):
        page = self.client.get(LOGIN)
        self.assertContains(page, 'action="/accounts/google/login/?process=login"')
        self.assertNotContains(page, "test-secret")
        params = self.start()
        self.assertEqual(params["client_id"], CLIENT_ID)
        self.assertEqual(
            params["redirect_uri"], "http://testserver/accounts/google/login/callback/"
        )
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertTrue(params["state"])
        self.google(state=params["state"])
        self.assertTrue(self.token_requests[0]["code_verifier"])

    def test_new_google_user_is_registered_and_signed_in(self):
        response = self.google()
        self.assertRedirects(response, "/dashboard/", target_status_code=302)
        user = User.objects.get()
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        self.assertEqual((user.role, user.status), (Role.STAFF, "active"))
        self.assertEqual((user.email, user.full_name), ("user@example.com", "Grace Google"))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(self.client.get("/dashboard/admin/").status_code, 403)

        self.client.logout()
        self.assertRedirects(self.google(), "/dashboard/", target_status_code=302)
        self.assertEqual(self.client.get("/dashboard/sales/").status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    @override_settings(ACCOUNT_SIGNUP_ENABLED=False)
    def test_closed_registration_refuses_unknown_google_users(self):
        self.assertContains(self.google(), "Registration is closed")
        self.assertFalse(User.objects.exists())
        self.assertSignedOut()

    def test_linked_google_users_sign_in_while_registration_is_closed(self):
        self.google()
        self.client.logout()
        with self.settings(ACCOUNT_SIGNUP_ENABLED=False):
            self.google()
            self.assertEqual(self.client.get("/dashboard/sales/").status_code, 200)

    def test_suspended_google_user_is_refused(self):
        self.google()
        self.client.logout()
        User.objects.update(status="suspended")
        self.assertRedirects(self.google(), reverse("account_inactive"))
        self.assertSignedOut()

    def test_existing_password_account_is_linked_after_its_password(self):
        user = make_user("user@example.com", role=Role.MANAGER)
        self.assertRedirects(self.google(email="User@Example.com"), LINK)
        self.assertFalse(SocialAccount.objects.exists())
        self.assertSignedOut()

        response = self.client.post(LINK, {"password": "wrong"})
        self.assertContains(response, "Incorrect password.")
        self.assertFalse(SocialAccount.objects.exists())

        response = self.client.post(LINK, {"password": PASSWORD})
        self.assertRedirects(response, reverse("dashboard"), target_status_code=302)
        self.assertEqual(SocialAccount.objects.get().user, user)
        self.assertEqual(User.objects.count(), 1)
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))

        self.client.logout()
        self.assertRedirects(
            self.google(), reverse("dashboard"), target_status_code=302
        )

    def test_linking_does_not_bypass_suspension(self):
        make_user("user@example.com", status="suspended")
        self.google()
        response = self.client.post(LINK, {"password": PASSWORD})
        self.assertRedirects(response, reverse("account_inactive"))
        self.assertSignedOut()

    def test_link_guessing_is_limited(self):
        make_user("user@example.com")
        self.google()
        for _ in range(5):
            self.client.post(LINK, {"password": "wrong"})
        response = self.client.post(LINK, {"password": PASSWORD})
        self.assertContains(response, "Too many failed sign-in attempts.")
        self.assertFalse(SocialAccount.objects.exists())

    def test_link_page_needs_a_google_identity(self):
        self.assertRedirects(self.client.get(LINK), LOGIN)

    def test_unverified_google_email_is_refused(self):
        response = self.google(email_verified=False)
        self.assertRedirects(response, LOGIN, fetch_redirect_response=False)
        self.assertContains(self.client.get(LOGIN), "Google has not verified")
        self.assertFalse(User.objects.exists())

    def test_forged_responses_are_refused(self):
        forgeries = {
            "unknown state": {"state": "forged"},
            "other audience": {"aud": "another-app"},
            "other issuer": {"iss": "https://evil.example"},
            "expired token": {"exp": int(time.time()) - 60},
        }
        for name, claims in forgeries.items():
            with self.subTest(name), self.assertLogs("apps.accounts.adapters", "WARNING"):
                response = self.google(**claims)
                self.assertRedirects(response, LOGIN, fetch_redirect_response=False)
                self.assertContains(self.client.get(LOGIN), "could not be completed")
        self.assertFalse(User.objects.exists())

    def test_state_works_once_and_only_in_its_own_session(self):
        state = self.start()["state"]
        other = self.client_class()
        with self.assertLogs("apps.accounts.adapters", "WARNING"):
            other.get(reverse("google_callback"), {"code": "abc", "state": state})
        self.google(state=state)
        with self.assertLogs("apps.accounts.adapters", "WARNING"):
            self.google(state=state)
        self.assertEqual(User.objects.count(), 1)

    def test_cancelling_returns_to_sign_in(self):
        state = self.start()["state"]
        response = self.client.get(
            reverse("google_callback"), {"error": "access_denied", "state": state}
        )
        self.assertRedirects(response, LOGIN, fetch_redirect_response=False)
        self.assertContains(self.client.get(LOGIN), "Google sign-in was cancelled.")


@override_settings(GOOGLE_ENABLED=False, SOCIALACCOUNT_PROVIDERS={"google": {"APPS": []}})
class GoogleNotConfiguredTests(AccountTestCase):
    def test_button_is_absent_and_route_closed(self):
        self.assertNotContains(self.client.get(LOGIN), "Continue with Google")
        self.assertEqual(self.client.post(reverse("google_login")).status_code, 404)

    @override_settings(DEBUG=True)
    def test_development_shows_a_disabled_button_with_setup_hint(self):
        response = self.client.get(LOGIN)
        self.assertContains(response, "disabled")
        self.assertContains(response, "GOOGLE_CLIENT_ID")
