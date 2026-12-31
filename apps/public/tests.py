import re
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from django.contrib.staticfiles import finders
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.tests.utils import make_user

from .models import ContactMessage


class PageParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids, self.links, self.assets, self.headings = [], [], [], []
        self.images_without_alt = 0
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href"))
        if tag in {"img", "script", "use", "link", "source"}:
            url = attrs.get("src") or attrs.get("href") or attrs.get("srcset")
            self.assets.append(url)
        if tag == "img" and "alt" not in attrs:
            self.images_without_alt += 1
        if re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))


class PublicPageTests(TestCase):
    pages = [
        "/",
        "/terms/",
        "/accounts/login/",
        "/accounts/signup/",
        "/accounts/password/reset/",
        "/accounts/password/reset/sent/",
        "/accounts/password/reset/complete/",
    ]

    def test_links_and_assets_resolve(self):
        home_ids = PageParser(self.client.get("/").content.decode()).ids
        for url in self.pages:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            page = PageParser(response.content.decode())
            self.assertEqual(len(page.ids), len(set(page.ids)), f"duplicate id on {url}")
            for link in page.links:
                path, _, fragment = link.partition("#")
                if path:
                    # The dashboard link leads visitors to the sign-in page first.
                    page_there = self.client.get(path, follow=True)
                    self.assertEqual(page_there.status_code, 200, link)
                if fragment:
                    self.assertIn(fragment, home_ids if path == "/" else page.ids, link)
            for asset in page.assets:
                if not asset.startswith("/static/"):
                    continue
                path, _, symbol = asset.removeprefix("/static/").partition("#")
                found = finders.find(path)
                self.assertTrue(found, asset)
                if symbol:
                    self.assertIn(f'id="{symbol}"', Path(found).read_text("utf-8"))

    def test_structure(self):
        for url in self.pages:
            page = PageParser(self.client.get(url).content.decode())
            self.assertEqual(page.headings.count(1), 1, url)
            self.assertEqual(page.images_without_alt, 0, url)
            for previous, current in zip(page.headings, page.headings[1:]):
                self.assertLessEqual(current, previous + 1, url)
        home = self.client.get("/")
        self.assertContains(home, '<meta name="description"')
        self.assertContains(home, "<title>StockFlow | Inventory Management System</title>")

    def test_hero_buttons_lead_to_the_dashboard_and_the_features(self):
        home = self.client.get("/")
        self.assertContains(
            home, '<a class="sf-btn sf-btn--main" href="/dashboard/">Go to dashboard</a>'
        )
        self.assertContains(home, 'href="#features">See features</a>')
        self.assertContains(home, 'id="features"')
        self.assertRedirects(
            self.client.get("/dashboard/"), "/accounts/login/?next=/dashboard/"
        )

    def test_email_in_the_address_is_kept_on_the_registration_form(self):
        response = self.client.get("/accounts/signup/", {"email": "sam@example.com"})
        self.assertContains(response, 'value="sam@example.com"')

    def test_signed_in_visitors_get_the_dashboard_instead_of_registration(self):
        self.client.force_login(make_user())
        home = self.client.get("/")
        self.assertContains(home, "Go to dashboard")
        self.assertNotContains(home, "/accounts/signup/")
        self.assertNotContains(home, "/accounts/login/")

    def test_contact_details_appear_only_when_configured(self):
        self.assertNotContains(self.client.get("/"), "contact-details")
        with override_settings(CONTACT_PUBLIC_EMAIL="hello@example.com"):
            self.assertContains(self.client.get("/"), "mailto:hello@example.com")

    @override_settings(DEBUG=False)
    def test_unknown_pages_show_the_404_page(self):
        response = self.client.get("/nope/")
        self.assertContains(response, "Page not found", status_code=404)


@override_settings(CONTACT_RECIPIENT_EMAIL="owner@example.com")
class ContactTests(TestCase):
    data = {
        "name": "Sam Lee",
        "email": "sam@example.com",
        "subject": "Demo",
        "message": "Can we see it?",
    }

    def send(self, **overrides):
        return self.client.post(reverse("contact"), {**self.data, **overrides})

    def test_valid_message_is_stored_and_emailed(self):
        response = self.send()
        self.assertRedirects(response, "/#contact", fetch_redirect_response=False)
        self.assertContains(self.client.get("/"), "Your message has been sent.")
        self.assertEqual(ContactMessage.objects.get().subject, "Demo")
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])
        self.assertEqual(mail.outbox[0].reply_to, ["sam@example.com"])

    def test_invalid_message_keeps_what_was_typed(self):
        response = self.send(email="nope", message="")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(set(response.context["form"].errors), {"email", "message"})
        self.assertContains(response, "Sam Lee", status_code=422)
        self.assertFalse(ContactMessage.objects.exists())

    def test_line_breaks_cannot_inject_headers(self):
        self.send(subject="Hi\r\nBcc: everyone@example.com")
        self.assertEqual(
            mail.outbox[0].subject, "StockFlow enquiry: Hi Bcc: everyone@example.com"
        )

    def test_honeypot_discards_bots(self):
        self.send(website="http://spam.example")
        self.assertFalse(ContactMessage.objects.exists())

    def test_rate_limit(self):
        for _ in range(5):
            self.assertEqual(self.send().status_code, 302)
        self.assertContains(self.send(), "Too many messages", status_code=422)
        self.assertEqual(ContactMessage.objects.count(), 5)

    def test_mail_failure_does_not_lose_the_message(self):
        with patch("apps.public.views.EmailMessage.send", side_effect=OSError):
            with self.assertLogs("apps.public.views", "ERROR"):
                self.send()
        self.assertEqual(ContactMessage.objects.count(), 1)

    def test_get_goes_to_the_form(self):
        self.assertRedirects(
            self.client.get(reverse("contact")), "/#contact", fetch_redirect_response=False
        )
