from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import Role
from config.settings import PASSWORD_HASHERS

from .utils import PASSWORD, AccountTestCase, make_user


class LoginTests(AccountTestCase):
    def test_valid_credentials_sign_in(self):
        make_user()
        self.assertRedirects(
            self.sign_in(), reverse("dashboard"), target_status_code=302
        )
        self.assertEqual(self.client.get("/dashboard/sales/").status_code, 200)

    def test_email_is_case_insensitive(self):
        make_user("Mixed.Case@Example.com")
        response = self.sign_in("mixed.CASE@example.com")
        self.assertRedirects(response, reverse("dashboard"), target_status_code=302)

    def test_wrong_password_and_unknown_email_look_the_same(self):
        make_user()
        for email in ("user@example.com", "nobody@example.com"):
            response = self.sign_in(email, "wrong-password")
            self.assertContains(response, "Incorrect email address or password.")
        self.assertSignedOut()

    def test_empty_form_shows_an_error_per_field(self):
        response = self.sign_in("", "")
        self.assertFormError(response.context["form"], "login", "This field is required.")
        self.assertFormError(
            response.context["form"], "password", "This field is required."
        )

    def test_blocked_accounts_see_their_status_and_stay_signed_out(self):
        blocked = {
            "Account suspended": make_user("s@example.com", status="suspended"),
            "Account inactive": make_user("i@example.com", is_active=False),
        }
        for heading, user in blocked.items():
            with self.subTest(heading):
                response = self.sign_in(user.email)
                self.assertRedirects(response, reverse("account_inactive"))
                self.assertContains(self.client.get(response.url), heading)
                self.assertSignedOut()

    def test_status_is_not_revealed_without_the_password(self):
        make_user(status="suspended")
        response = self.sign_in(password="wrong-password")
        self.assertContains(response, "Incorrect email address or password.")
        self.assertRedirects(
            self.client.get(reverse("account_inactive")), reverse("account_login")
        )

    def test_repeated_failures_lock_the_address_even_for_the_right_password(self):
        make_user()
        for _ in range(5):
            self.sign_in(password="wrong-password")
        self.assertContains(self.sign_in(), "Too many failed sign-in attempts.")
        self.assertSignedOut()

    def test_remember_me_controls_session_length(self):
        make_user()
        self.sign_in()
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        self.sign_in(remember="on")
        self.assertEqual(
            self.client.session.get_expiry_age(), settings.SESSION_COOKIE_AGE
        )

    def test_next_is_followed_only_within_the_site(self):
        make_user()
        response = self.sign_in(next="/dashboard/sales/")
        self.assertRedirects(response, "/dashboard/sales/")
        self.client.logout()
        response = self.sign_in(next="https://evil.example/")
        self.assertRedirects(response, reverse("dashboard"), target_status_code=302)

    def test_signed_in_visitors_skip_the_login_page(self):
        self.client.force_login(make_user())
        response = self.client.get(reverse("account_login"))
        self.assertRedirects(response, reverse("dashboard"), target_status_code=302)

    def test_logout_ends_the_session(self):
        make_user()
        self.sign_in()
        old_session = self.client.cookies["sessionid"].value
        self.assertContains(
            self.client.get(reverse("account_logout")), "Sign out of StockFlow?"
        )
        response = self.client.post(reverse("account_logout"), follow=True)
        self.assertRedirects(response, reverse("account_login"))
        self.assertContains(response, "You have signed out.")
        self.client.cookies["sessionid"] = old_session
        self.assertSignedOut()

    def test_csrf_token_is_required(self):
        make_user()
        client = self.client_class(enforce_csrf_checks=True)
        response = client.post(
            reverse("account_login"),
            {"login": "user@example.com", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(PASSWORD_HASHERS=PASSWORD_HASHERS)
    def test_passwords_are_stored_with_a_strong_hash(self):
        user = make_user()
        self.assertTrue(user.password.startswith("argon2$argon2id$"))
        self.assertTrue(user.check_password(PASSWORD))

    @override_settings(PASSWORD_HASHERS=PASSWORD_HASHERS)
    def test_passwords_stored_the_old_way_still_work_and_are_converted(self):
        user = make_user()
        old = make_password(PASSWORD, hasher="pbkdf2_sha256")
        User.objects.filter(pk=user.pk).update(password=old)
        self.sign_in(password="Wrong-horse-42")
        self.assertSignedOut()
        for _ in range(2):
            self.sign_in()
            self.assertEqual(self.client.get("/dashboard/sales/").status_code, 200)
            user.refresh_from_db()
            self.assertTrue(user.password.startswith("argon2$argon2id$"))
            self.client.post(reverse("account_logout"))

    def test_django_admin_also_refuses_blocked_accounts(self):
        user = User.objects.create_superuser(
            "root@example.com", PASSWORD, full_name="Root"
        )
        self.assertEqual((user.role, user.status), (Role.ADMINISTRATOR, "active"))
        credentials = {"username": user.email, "password": PASSWORD}
        User.objects.filter(pk=user.pk).update(status="suspended")
        self.assertContains(
            self.client.post("/admin/login/", credentials), "Please enter the correct"
        )
        User.objects.filter(pk=user.pk).update(status="active")
        self.client.post("/admin/login/", credentials)
        self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 200)
        self.assertEqual(
            self.client.get(f"/admin/accounts/user/{user.pk}/change/").status_code, 200
        )
        self.assertEqual(self.client.get("/admin/accounts/user/add/").status_code, 200)
