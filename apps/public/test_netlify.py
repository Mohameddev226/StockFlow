import time

import jwt
from django.test import TestCase, override_settings

from apps.accounts.tests.utils import PASSWORD, make_admin, make_user
from apps.audit.models import AuditLog
from netlify_build import front_page

SECRET = "a-shared-secret-of-at-least-32-bytes"


@override_settings(
    SITE_HOST="shop.netlify.app",
    PROXY_SECRET=SECRET,
    ALLOWED_HOSTS=["shop.netlify.app"],
    ALLAUTH_TRUSTED_PROXY_COUNT=1,
)
class NetlifyTests(TestCase):
    def headers(self, secret=SECRET, **claims):
        claims = {"iss": "netlify", "exp": time.time() + 60, **claims}
        return {
            "host": "stockflow.onrender.com",
            "x-nf-sign": jwt.encode(claims, secret, algorithm="HS256"),
            "x-nf-client-connection-ip": "203.0.113.7",
            "x-forwarded-for": "198.51.100.1, 10.0.0.1",
        }

    def test_pages_use_the_public_address(self):
        response = self.client.get("/", headers=self.headers())
        self.assertContains(response, 'href="http://shop.netlify.app/"')
        self.assertNotContains(response, "onrender.com")

    def test_pages_are_never_kept_by_netlify(self):
        for url in ("/", "/terms/", "/missing/"):
            response = self.client.get(url, headers=self.headers())
            self.assertEqual(response["Cache-Control"], "private")

    def test_forms_work_and_the_visitors_address_is_recorded(self):
        make_admin()
        self.client.handler.enforce_csrf_checks = True
        self.client.get("/accounts/login/", headers=self.headers())
        data = {
            "login": "admin@example.com",
            "password": PASSWORD,
            "csrfmiddlewaretoken": self.client.cookies["csrftoken"].value,
        }
        for origin, status in (
            ("http://evil.example", 403),
            ("http://shop.netlify.app", 302),
        ):
            response = self.client.post(
                "/accounts/login/", data, headers={**self.headers(), "origin": origin}
            )
            self.assertEqual(response.status_code, status)
        self.assertEqual(AuditLog.objects.latest("pk").ip_address, "203.0.113.7")

    def test_direct_visits_go_to_the_public_address(self):
        response = self.client.get(
            "/products/?q=tea", headers={"host": "stockflow.onrender.com"}
        )
        self.assertRedirects(
            response,
            "https://shop.netlify.app/products/?q=tea",
            fetch_redirect_response=False,
        )

    def test_only_netlify_can_pass_requests_on(self):
        unsigned = self.headers()
        del unsigned["x-nf-sign"]
        for headers in (
            unsigned,
            self.headers(secret="another-secret-of-at-least-32-bytes"),
            self.headers(iss="someone"),
            self.headers(exp=time.time() - 60),
        ):
            response = self.client.get("/", headers=headers)
            self.assertContains(response, "PROXY_SECRET", status_code=403)


class WithoutNetlifyTests(TestCase):
    def test_netlify_headers_mean_nothing(self):
        response = self.client.get("/", headers={"x-nf-sign": "x"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Cache-Control", response)


@override_settings(ALLOWED_HOSTS=["shop.netlify.app"])
class FrontPageCopyTests(TestCase):
    def test_copy_is_made_without_a_database(self):
        with self.assertNumQueries(0):
            page = front_page("shop.netlify.app")
        self.assertIn('href="https://shop.netlify.app/"', page)
        for part in ('id="waking"', 'class="site-actions"', "js/wake.js", "sfc-fields"):
            self.assertIn(part, page)
        # The boxes in the message are drawn with shapes of the front page.
        for shape in ("sf-blue", "sf-orange"):
            self.assertIn(f'id="{shape}"', page)

    def test_live_page_has_what_the_copy_misses(self):
        self.client.force_login(make_user())
        self.client.post(
            "/contact/",
            {
                "name": "Visitor",
                "email": "visitor@example.com",
                "subject": "Question",
                "message": "Do you deliver on Friday?",
            },
            headers={"host": "shop.netlify.app"},
        )
        live = self.client.get("/live/", headers={"host": "shop.netlify.app"})
        self.assertContains(live, "csrfmiddlewaretoken")
        self.assertContains(live, "Your message has been sent")
        self.assertContains(live, "btn-dashboard")
