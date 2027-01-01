"""The checks in tests.py again, without the limits of ROLE_LIMITS."""

from apps.accounts.tests.utils import lift_role_limits

from . import tests
from .tests import ADMIN, ALLOWED, EVERYONE, MENU


class OpenAccessTests(tests.AccessTests):
    """Everyone uses everything, except user management."""

    allowed = {
        name: {ADMIN} if name.startswith("user_") else EVERYONE for name in ALLOWED
    }
    menu = {
        role: [label for label in MENU[ADMIN] if role == ADMIN or label != "User Management"]
        for role in EVERYONE
    }
    net_profit = EVERYONE

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        lift_role_limits()
