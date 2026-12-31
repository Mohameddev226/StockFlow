import os
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from apps.accounts.models import User
from apps.accounts.roles import Role

from .utils import PASSWORD, make_user


class FirstAdminTests(TestCase):
    def run_command(self, email="Boss@Example.com", password=PASSWORD):
        values = {"ADMIN_EMAIL": email, "ADMIN_PASSWORD": password}
        out = StringIO()
        with patch.dict(os.environ, values):
            call_command("first_admin", stdout=out)
        self.assertNotIn(PASSWORD, out.getvalue())

    def test_creates_an_administrator_who_can_sign_in(self):
        self.run_command()
        user = User.objects.get()
        self.assertEqual((user.email, user.role), ("boss@example.com", Role.ADMINISTRATOR))
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertTrue(self.client.login(email=user.email, password=PASSWORD))

    def test_does_nothing_once_there_is_an_administrator(self):
        self.run_command()
        self.run_command(email="second@example.com", password="Another-horse-43")
        self.assertTrue(User.objects.get().check_password(PASSWORD))
        self.run_command(email="", password="")

    def test_never_promotes_an_existing_account(self):
        make_user("boss@example.com")
        with self.assertRaisesMessage(CommandError, "already exists"):
            self.run_command()
        self.assertEqual(User.objects.get().role, Role.STAFF)

    def test_refuses_missing_or_weak_values(self):
        for values in (
            {"email": ""},
            {"password": ""},
            {"email": "boss"},
            {"password": "password123"},
        ):
            with self.subTest(values), self.assertRaises(CommandError):
                self.run_command(**values)
        self.assertFalse(User.objects.exists())
