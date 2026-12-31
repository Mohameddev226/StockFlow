import re
from datetime import datetime, timedelta
from smtplib import SMTPServerDisconnected
from unittest.mock import patch

from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from django.test import override_settings
from django.urls import reverse

from .utils import AccountTestCase, make_user

NEW_PASSWORD = "Another-horse-43"


class PasswordResetTests(AccountTestCase):
    def request_link(self, email="user@example.com"):
        response = self.client.post(reverse("account_reset_password"), {"email": email})
        self.assertRedirects(response, reverse("account_reset_password_done"))
        return response

    def emailed_link(self):
        return re.search(r"http://testserver(\S+)", mail.outbox[-1].body).group(1)

    def test_full_recovery(self):
        make_user()
        self.request_link()
        self.assertEqual(mail.outbox[0].subject, "Reset your StockFlow password")
        link = self.emailed_link()

        form_page = self.client.get(link, follow=True)
        self.assertContains(form_page, "Set a new password")
        form_url = form_page.redirect_chain[-1][0]

        mismatch = {"password1": NEW_PASSWORD, "password2": "Something-else-9"}
        self.assertIn(
            "password2", self.client.post(form_url, mismatch).context["form"].errors
        )
        weak = {"password1": "short", "password2": "short"}
        self.assertIn(
            "password1", self.client.post(form_url, weak).context["form"].errors
        )

        response = self.client.post(
            form_url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
        )
        self.assertRedirects(response, reverse("account_reset_password_from_key_done"))
        self.assertContains(self.sign_in(), "Incorrect email address or password.")
        self.assertRedirects(
            self.sign_in(password=NEW_PASSWORD),
            reverse("dashboard"),
            target_status_code=302,
        )
        self.client.logout()
        self.assertContains(self.client.get(link), "This link no longer works")

    def test_unknown_address_gets_the_same_response_and_no_email(self):
        make_user()
        known = self.request_link()
        unknown = self.request_link("nobody@example.com")
        self.assertEqual(known.url, unknown.url)
        self.assertEqual([m.to for m in mail.outbox], [["user@example.com"]])

    def test_mail_failure_does_not_reveal_registered_addresses(self):
        make_user()
        with patch(
            "django.core.mail.EmailMessage.send", side_effect=SMTPServerDisconnected
        ), self.assertLogs("apps.accounts.adapters", "ERROR"):
            self.request_link()

    def test_link_expires_after_an_hour(self):
        make_user()
        self.request_link()
        later = datetime.now() + timedelta(minutes=61)
        with patch.object(PasswordResetTokenGenerator, "_now", return_value=later):
            response = self.client.get(self.emailed_link())
        self.assertContains(response, "This link no longer works")

    def test_tampered_link_is_refused(self):
        response = self.client.get("/accounts/password/reset/key/1-abc-def/")
        self.assertContains(response, "This link no longer works")

    def test_reset_does_not_bypass_suspension(self):
        make_user(status="suspended")
        self.request_link()
        form_url = self.client.get(self.emailed_link()).url
        self.client.post(
            form_url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD}
        )
        self.assertRedirects(
            self.sign_in(password=NEW_PASSWORD), reverse("account_inactive")
        )

    @override_settings(EMAIL_ENABLED=False)
    def test_without_email_nobody_is_promised_a_link(self):
        make_user()
        url = reverse("account_reset_password")
        for response in (
            self.client.get(url),
            self.client.post(url, {"email": "user@example.com"}),
        ):
            self.assertContains(response, "Ask your administrator")
            self.assertNotContains(response, "Send Reset Link")
        self.assertEqual(mail.outbox, [])
