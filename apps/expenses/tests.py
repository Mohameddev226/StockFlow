from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_admin, make_user
from apps.audit.models import AuditLog
from apps.core.testing import read_xlsx

from .models import Expense


class ExpenseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()
        cls.today = timezone.localdate()

    def setUp(self):
        self.client.force_login(self.admin)

    def add(self, category="rent", amount="450", days_ago=0, **fields):
        return Expense.objects.create(
            category=category,
            amount=Decimal(amount),
            date=self.today - timedelta(days=days_ago),
            created_by=self.admin,
            **fields,
        )

    def post(self, url=None, **data):
        form = {
            "category": "electricity",
            "amount": "64.20",
            "date": str(self.today),
            "description": "December",
        }
        return self.client.post(url or reverse("expense_add"), {**form, **data})

    def table(self, **query):
        return self.client.get(reverse("expense_list"), query).context["table"]

    def test_add_edit_and_delete(self):
        self.assertRedirects(self.post(), reverse("expense_list"))
        expense = Expense.objects.get()
        self.assertEqual(expense.amount, Decimal("64.20"))
        self.assertEqual((expense.category, expense.created_by), ("electricity", self.admin))

        self.post(reverse("expense_edit", args=[expense.pk]), amount="70")
        expense.refresh_from_db()
        self.assertEqual(expense.amount, 70)

        url = reverse("expense_delete", args=[expense.pk])
        self.assertContains(self.client.get(url), "Electricity, $70")
        self.assertRedirects(self.client.post(url), reverse("expense_list"))
        self.assertFalse(Expense.objects.exists())

        entries = AuditLog.objects.filter(subject__startswith="Expense").order_by("pk")
        self.assertEqual([e.action for e in entries], ["added", "changed", "deleted"])
        self.assertIn("64.20 to 70", entries[1].details)

    def test_editing_keeps_the_person_who_added_it(self):
        expense = self.add()
        self.client.force_login(make_admin("second@example.com"))
        self.post(reverse("expense_edit", args=[expense.pk]))
        expense.refresh_from_db()
        self.assertEqual((expense.amount, expense.created_by), (Decimal("64.20"), self.admin))

    def test_mistakes_are_refused(self):
        tomorrow = str(self.today + timedelta(days=1))
        for field, value, message in (
            ("amount", "0", "Enter an amount above zero."),
            ("amount", "-5", "Enter an amount above zero."),
            ("amount", "", "This field is required."),
            ("amount", "1.234", "Ensure that there are no more than 2 decimal places."),
            ("category", "", "This field is required."),
            ("category", "gold", "Select a valid choice."),
            ("date", tomorrow, "This date is in the future."),
            ("date", "yesterday", "Enter a valid date."),
        ):
            with self.subTest(field, value=value):
                self.assertContains(self.post(**{field: value}), message)
        self.assertFalse(Expense.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add(amount="0")

    def test_filters_and_total(self):
        self.add("rent", "450", 28)
        self.add("rent", "450", 58, description="November")
        self.add("electricity", "64.20", 1, description="Main shop")
        week = {"start": str(self.today - timedelta(days=6)), "end": str(self.today)}
        for query, total in (
            ({}, "964.20"),
            ({"category": "rent"}, "900"),
            (week, "64.20"),
            ({"q": "RENT"}, "900"),
            ({"q": "shop"}, "64.20"),
            ({"q": "november", "category": "rent"}, "450"),
        ):
            with self.subTest(query):
                self.assertEqual(self.table(**query).totals["Amount"], Decimal(total))
        page = self.client.get(reverse("expense_list"), {"category": "water"})
        self.assertContains(page, "Nothing matches these filters.")

    def test_total_covers_every_page(self):
        for days in range(30):
            self.add(amount="10", days_ago=days)
        table = self.table()
        self.assertEqual(len(table.rows), 25)
        self.assertEqual(table.totals["Amount"], 300)
        self.assertEqual(table.total_label, "Total of all pages")

    def test_download(self):
        self.add(description="=1+1")
        rows = read_xlsx(self.client.get(reverse("expense_list"), {"format": "xlsx"}))
        self.assertEqual(rows[0], ["Category", "Date", "Description", "Person", "Amount"])
        self.assertEqual((rows[1][0], rows[1][2], rows[1][4]), ("Rent", "=1+1", 450))
        self.assertEqual((rows[2][0], rows[2][4]), ("Total", 450))

    def test_only_administrators(self):
        expense = self.add()
        for role in (Role.MANAGER, Role.STAFF):
            self.client.force_login(make_user(f"{role}@example.com", role=role))
            for url in (
                reverse("expense_list"),
                reverse("expense_list") + "?format=xlsx",
                reverse("expense_add"),
                reverse("expense_edit", args=[expense.pk]),
                reverse("expense_delete", args=[expense.pk]),
            ):
                with self.subTest(url, role=role):
                    self.assertEqual(self.client.get(url).status_code, 403)
                    self.assertEqual(self.post(url).status_code, 403)
        self.assertEqual(Expense.objects.get().amount, 450)
