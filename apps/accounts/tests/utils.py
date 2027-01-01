from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import Role
from apps.accounts.signals import sync_role_groups

PASSWORD = "Correct-horse-42"


def make_user(email="user@example.com", *, status="active", **fields):
    fields.setdefault("full_name", "Test User")
    return User.objects.create_user(email, PASSWORD, status=status, **fields)


def make_admin(email="admin@example.com", **fields):
    return make_user(
        email, role=Role.ADMINISTRATOR, full_name="Ada Admin", **fields
    )


def lift_role_limits():
    """Give every role what it has without ROLE_LIMITS, until the test ends."""
    with override_settings(ROLE_LIMITS=False):
        sync_role_groups(using="default")


class AccountTestCase(TestCase):
    def sign_in(self, email="user@example.com", password=PASSWORD, **data):
        return self.client.post(
            reverse("account_login"), {"login": email, "password": password, **data}
        )

    def assertSignedOut(self):
        response = self.client.get(reverse("dashboard"))
        self.assertRedirects(
            response, reverse("account_login") + "?next=/dashboard/"
        )
