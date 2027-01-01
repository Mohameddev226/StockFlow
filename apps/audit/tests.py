from django.test import TestCase
from django.urls import reverse

from apps.accounts.tests.utils import (
    PASSWORD,
    lift_role_limits,
    make_admin,
    make_user,
)
from apps.core.testing import make_product, read_xlsx
from apps.inventory.models import Product

from .models import AuditLog


class AuditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()

    def sign_in(self, password=PASSWORD):
        return self.client.post(
            reverse("account_login"), {"login": self.admin.email, "password": password}
        )

    def test_sign_in_and_out(self):
        self.sign_in("wrong password")
        self.sign_in()
        self.client.post(reverse("account_logout"))
        entries = AuditLog.objects.order_by("pk")
        self.assertEqual(
            [entry.action for entry in entries],
            ["failed to sign in", "signed in", "signed out"],
        )
        self.assertIn(self.admin.email, entries[0].subject)
        self.assertNotIn("wrong password", f"{entries[0].subject}{entries[0].details}")
        self.assertEqual(entries[1].user, self.admin)
        self.assertEqual(entries[1].ip_address, "127.0.0.1")

    def test_personal_details_are_only_for_administrators(self):
        lift_role_limits()
        self.sign_in("wrong password")
        self.sign_in()
        pages = {}
        for user in (self.admin, make_user("s@example.com")):
            self.client.force_login(user)
            page = self.client.get(reverse("audit_list")).content.decode()
            file = self.client.get(reverse("audit_list"), {"format": "xlsx"})
            pages[user] = page + str(read_xlsx(file))
        own, other = pages.values()
        for text in ("IP address", "127.0.0.1", f"Address {self.admin.email}"):
            self.assertIn(text, own)
            self.assertNotIn(text, other)
        self.assertIn("Signed in", other)

    def test_changes_show_the_old_and_the_new_value(self):
        product = make_product(self.admin)
        self.client.force_login(self.admin)
        data = {
            "name": product.name,
            "sku": product.sku,
            "unit": product.unit_id,
            "price": "800",
            "cost": "600",
            "reorder_level": 10,
            "is_active": "on",
        }
        url = reverse("product_edit", args=[product.pk])
        AuditLog.objects.all()._raw_delete("default")
        self.client.post(url, data)
        entry = AuditLog.objects.get()
        self.assertEqual((entry.action, entry.user), ("changed", self.admin))
        self.assertEqual(entry.subject, "Product Laptop Dell")
        self.assertIn("850.00 to 800", entry.details)
        # Saving again without changing anything isn't worth an entry.
        self.client.post(url, data)
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_a_deleted_record_stays_in_the_log(self):
        product = make_product(self.admin, stock=0)
        self.client.force_login(self.admin)
        self.client.post(reverse("product_delete", args=[product.pk]))
        self.assertFalse(Product.objects.exists())
        entry = AuditLog.objects.get(action="deleted")
        self.assertEqual(entry.subject, "Product Laptop Dell")

    def test_a_refused_delete_leaves_no_entry(self):
        product = make_product(self.admin, stock=5)
        self.client.force_login(self.admin)
        page = self.client.post(
            reverse("product_delete", args=[product.pk]), follow=True
        )
        self.assertContains(page, "is used by other records")
        self.assertTrue(Product.objects.exists())
        self.assertFalse(AuditLog.objects.filter(action="deleted").exists())

    def test_entries_cannot_be_changed(self):
        entry = AuditLog.objects.create(user_name="Ada", action="added")
        entry.action = "changed"
        with self.assertRaises(TypeError):
            entry.save()
        with self.assertRaises(TypeError):
            entry.delete()

    def test_role_changes_and_new_accounts_are_logged(self):
        staff = make_user("s@example.com", full_name="Sara Staff")
        self.client.force_login(self.admin)
        self.client.post(
            reverse("user_review", args=[staff.pk]),
            {"action": "change_role", "role": "manager"},
        )
        self.assertTrue(AuditLog.objects.filter(subject__contains="Sara Staff").exists())

    def test_search_filter_and_download(self):
        AuditLog.objects.create(user_name="Ada", action="added", subject="Product A")
        AuditLog.objects.create(user_name="Bob", action="deleted", subject="Product B")
        self.client.force_login(self.admin)
        AuditLog.objects.filter(action="signed in")._raw_delete("default")

        def people(**query):
            page = self.client.get(reverse("audit_list"), query)
            return [entry.user_name for entry in page.context["object_list"]]

        self.assertEqual(people(), ["Bob", "Ada"])
        self.assertEqual(people(q="product a"), ["Ada"])
        self.assertEqual(people(action="deleted"), ["Bob"])
        self.assertEqual(people(end="2020-01-01"), [])
        rows = read_xlsx(self.client.get(reverse("audit_list"), {"format": "xlsx"}))
        self.assertEqual([row[1] for row in rows], ["Person", "Bob", "Ada"])
