from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_admin, make_user
from apps.core.testing import make_product, order, read_xlsx, sell
from apps.expenses.models import Expense
from apps.inventory.models import Warehouse
from apps.trading import services
from apps.trading.models import Customer


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = make_user("m@example.com", role=Role.MANAGER)
        cls.laptop = make_product(cls.manager, "Laptop", 20, price="850", cost="600")
        cls.mouse = make_product(cls.manager, "Mouse", 5, price="25", cost="17.5")
        amal = Customer.objects.create(name="Amal")
        sale = sell(
            cls.manager,
            (cls.laptop, 3, "850"),
            (cls.mouse, 2, "25.50"),
            customer=amal,
            paid=False,
        )
        services.return_sale(
            sale, {sale.lines.first().pk: 1}, user=cls.manager, reason="Faulty"
        )
        sell(cls.manager, (cls.laptop, 1, "800"), days_ago=3)
        sell(cls.manager, (cls.laptop, 1, "999"), days_ago=60)

    def setUp(self):
        self.client.force_login(self.manager)

    def table(self, slug, **query):
        page = self.client.get(reverse("report", args=[slug]), query)
        self.assertEqual(page.status_code, 200)
        return page.context["table"]

    def test_sales_and_profit(self):
        table = self.table("sales")
        self.assertEqual([row["revenue"] for row in table.rows], [1751, 800])
        self.assertEqual(
            table.totals,
            {
                "Number of sales": 2,
                "Units": 5,
                "Sales": 2551,
                "Cost": 1835,
                "Gross profit": 716,
                "Margin": Decimal("28.1"),
            },
        )

    def test_period(self):
        today = timezone.localdate()
        day = str(today - timedelta(days=60))
        self.assertEqual(self.table("sales", start=day, end=day).totals["Sales"], 999)
        whole = self.table("sales", start=day, end=str(today))
        self.assertEqual(whole.totals["Sales"], 3550)
        # Dates that make no sense fall back to the last 30 days.
        for start, end in ((str(today), day), ("x", "y"), ("", "")):
            table = self.table("sales", start=start, end=end)
            self.assertEqual(table.totals["Sales"], 2551)

    def test_products_and_customers(self):
        rows = self.table("products").rows
        self.assertEqual(
            [(row["name"], row["units"], row["profit"]) for row in rows],
            [("Laptop", 3, 700), ("Mouse", 2, 16)],
        )
        rows = self.table("customers").rows
        self.assertEqual(
            [(row["customer"], row["revenue"], row["unpaid"]) for row in rows],
            [("Amal", 1751, 1751), (None, 800, 0)],
        )

    def test_net_profit(self):
        admin = make_admin()
        self.client.force_login(admin)
        today = timezone.localdate()
        for category, amount, days in (
            ("rent", "450", 1),
            ("electricity", "40.50", 2),
            ("electricity", "20", 3),
            ("rent", "9000", 45),
        ):
            Expense.objects.create(
                category=category,
                amount=Decimal(amount),
                date=today - timedelta(days=days),
                created_by=admin,
            )
        table = self.table("net-profit")
        self.assertEqual(
            [(row["item"], row["amount"]) for row in table.rows],
            [
                ("Sales", 2551),
                ("Cost of the goods sold", -1835),
                ("Rent", -450),
                ("Electricity", Decimal("-60.50")),
            ],
        )
        self.assertEqual(table.totals, {"Amount": Decimal("205.50")})
        # Each cost opens the expenses it is made of.
        page = self.client.get(table.rows[3]["url"])
        self.assertEqual(page.context["table"].totals["Amount"], Decimal("60.50"))
        rows = read_xlsx(
            self.client.get(reverse("report", args=["net-profit"]), {"format": "xlsx"})
        )
        self.assertEqual(rows[-1], ["Net profit", 205.5])

    def test_net_profit_is_for_administrators(self):
        page = self.client.get(reverse("report_index"))
        self.assertNotContains(page, "Net profit")
        self.assertNotContains(self.client.get("/reports/sales/"), "Net profit")
        self.assertEqual(self.client.get("/reports/net-profit/").status_code, 403)
        download = self.client.get("/reports/net-profit/?format=xlsx")
        self.assertEqual(download.status_code, 403)

    def test_chart(self):
        page = self.client.get(reverse("report", args=["sales"]))
        last = page.context["series"][-1]
        self.assertEqual((last["amount"], last["profit"]), (1751, 516))
        # A single day is one point, not a line.
        today = str(timezone.localdate())
        page = self.client.get("/reports/sales/", {"start": today, "end": today})
        self.assertIsNone(page.context["series"])
        self.assertEqual(page.context["table"].totals["Sales"], 1751)

    def test_purchases(self):
        kept = order(self.manager, (self.mouse, 10, "20"), receive=True)
        services.return_purchase(
            kept, {kept.lines.get().pk: 4}, user=self.manager, reason="Faulty"
        )
        order(self.manager, (self.mouse, 5, "20"))
        services.close_purchase(order(self.manager, (self.mouse, 100, "20")))
        totals = self.table("purchases").totals
        self.assertEqual(
            totals,
            {
                "Purchases": 2,
                "Ordered": 300,
                "Received": 200,
                "Returned": 80,
                "Received and kept": 120,
            },
        )

    def test_stock_value(self):
        shop = Warehouse.objects.create(name="Shop")
        make_product(self.manager, "Desk", 2, warehouse=shop, price="90", cost="50")
        totals = self.table("stock").totals
        self.assertEqual(totals["Stock value"], 16 * 600 + Decimal("52.5") + 100)
        totals = self.table("stock", warehouse=shop.pk).totals
        self.assertEqual((totals["Stock"], totals["Selling value"]), (2, 180))

    def test_low_stock(self):
        self.assertEqual([p.name for p in self.table("low-stock").rows], ["Mouse"])

    def test_download_has_the_same_figures(self):
        rows = read_xlsx(
            self.client.get(reverse("report", args=["sales"]), {"format": "xlsx"})
        )
        self.assertEqual(rows[0][3], "Sales")
        self.assertEqual((rows[-1][0], rows[-1][3]), ("Total", 2551))

    def test_empty_periods(self):
        self.client.force_login(make_admin())
        for slug in ("sales", "net-profit", "products", "customers", "purchases"):
            with self.subTest(slug):
                table = self.table(slug, start="2020-01-01", end="2020-01-31")
                self.assertEqual(list(table.rows), [])
