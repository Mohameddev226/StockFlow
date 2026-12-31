from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts.tests.utils import make_admin
from apps.audit.models import AuditLog
from apps.core.testing import make_product

from .models import Company


class SettingsTests(TestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)

    def save(self, **data):
        return self.client.post(
            reverse("settings"),
            {"name": "Baar Ubax", "currency_symbol": "Sh", **data},
            follow=True,
        )

    def test_currency_is_used_everywhere_after_saving(self):
        make_product(self.admin)
        self.assertContains(self.client.get(reverse("products")), "$850")
        self.assertContains(self.save(), "Baar Ubax was updated.")
        self.assertContains(self.client.get(reverse("products")), "Sh850")
        self.assertIn("Sh", AuditLog.objects.get(action="changed").details)

    def test_there_is_only_one_row(self):
        self.save()
        self.save(name="Other name")
        self.assertEqual(Company.objects.get().name, "Other name")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Company.objects.bulk_create([Company(pk=2, currency_symbol="$")])

    def test_mistakes_are_refused(self):
        self.save()
        self.assertEqual(self.save(name="", email="nonsense").status_code, 200)
        self.assertEqual(Company.objects.get().name, "Baar Ubax")
