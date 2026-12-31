from datetime import datetime, timedelta
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_admin, make_user
from apps.core.testing import make_product, order, sell
from apps.expenses.models import Expense
from apps.inventory import stock
from apps.inventory.models import Transfer, Warehouse
from apps.public.templatetags.ui import money, when
from apps.reports.periods import daily_sales
from apps.trading import services
from apps.trading.models import Customer, Sale, SaleLine, Supplier

from .metrics import sales_chart, sales_figures, scale_top

HOMES = {
    Role.ADMINISTRATOR: "/dashboard/admin/",
    Role.MANAGER: "/dashboard/inventory/",
    Role.STAFF: "/dashboard/sales/",
}


class RoleTests(TestCase):
    def test_each_role_lands_in_its_own_workspace(self):
        for role, home in HOMES.items():
            with self.subTest(role):
                self.client.force_login(make_user(f"{role}@example.com", role=role))
                self.assertRedirects(self.client.get("/dashboard/"), home)

    def test_role_permissions(self):
        staff = make_user("s@example.com")
        manager = make_user("m@example.com", role=Role.MANAGER)
        admin = make_admin()
        self.assertTrue(staff.has_perm("accounts.record_sales"))
        self.assertFalse(staff.has_perm("accounts.manage_products"))
        self.assertTrue(manager.has_perm("accounts.process_purchases"))
        self.assertFalse(manager.has_perm("accounts.manage_employees"))
        self.assertTrue(admin.has_perm("accounts.manage_system_settings"))


class FiguresTests(TestCase):
    """Every number on the dashboard comes from recorded documents."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()
        cls.manager = make_user("m@example.com", role=Role.MANAGER)
        cls.staff = make_user("s@example.com", full_name="Sara Staff")

    def open(self, user, **query):
        self.client.force_login(user)
        return self.client.get(HOMES[user.role], query)

    def cards(self, user, **query):
        cards = self.open(user, **query).context["cards"]
        return {name: card["value"] for name, card in cards.items()}

    def sales(self, user, days=7):
        return self.open(user, days=days).context["sales"]

    def series(self, user, days=7):
        return self.open(user, days=days).context["series"]

    def spend(self, amount, days_ago=0, category="rent"):
        return Expense.objects.create(
            category=category,
            amount=Decimal(amount),
            date=timezone.localdate() - timedelta(days=days_ago),
            created_by=self.admin,
        )

    def test_empty_system(self):
        page = self.open(self.admin)
        self.assertContains(page, "0 of 4 steps done")
        self.assertContains(page, reverse("product_import"))
        self.assertContains(page, "No sales in the last 7 days.")
        self.assertEqual(page.context["sales"]["total"], 0)
        self.assertIsNone(page.context["sales"]["change"])
        self.assertNotContains(self.open(self.staff), reverse("product_add"))

    def test_cards_follow_every_transaction(self):
        laptop = make_product(self.admin, stock=20, cost="600")
        make_product(self.admin, "Mouse", 3, cost="10")
        make_product(self.admin, "Cable", 0)
        Customer.objects.create(name="Amal")

        def values():
            cards = self.cards(self.admin)
            # Everything happens today, and nothing has been spent.
            self.assertEqual(cards["today"], cards["sales"])
            self.assertEqual(cards["net_profit"], cards["gross_profit"])
            self.assertEqual(cards["expenses"], "$0")
            names = (
                "products stock sales purchases gross_profit suppliers customers cost"
            )
            return [cards[name] for name in names.split()]

        self.assertEqual(values(), ["3", "$12,030", "$0", "$0", "$0", "0", "1", "$0"])
        purchase = order(self.admin, (laptop, 10, "600"))
        self.assertEqual(values()[1:6], ["$12,030", "$0", "$0", "$0", "1"])
        services.receive_purchase(purchase, {purchase.lines.get().pk: 10}, user=self.admin)
        self.assertEqual(values()[1:5], ["$18,030", "$0", "$6,000", "$0"])
        sale = sell(self.staff, (laptop, 4, "850.50"))
        self.assertEqual(values()[1:5], ["$15,630", "$3,402", "$6,000", "$1,002"])
        self.assertEqual(values()[-1], "$2,400")
        services.return_sale(
            sale, {sale.lines.get().pk: 2}, user=self.admin, reason="Faulty"
        )
        self.assertEqual(values()[1:5], ["$16,830", "$1,701", "$6,000", "$501"])
        services.return_purchase(
            purchase, {purchase.lines.get().pk: 1}, user=self.admin, reason="Faulty"
        )
        self.assertEqual(values()[1:5], ["$16,230", "$1,701", "$5,400", "$501"])

    def test_sections(self):
        shop = Warehouse.objects.create(name="Shop")
        laptop = make_product(self.admin, stock=20)
        make_product(self.admin, "Mouse", 3, warehouse=shop)
        make_product(self.admin, "Cable", 0)
        sale = sell(self.staff, (laptop, 1, "850"))
        purchase = order(self.manager, (laptop, 1, "600"))
        page = self.open(self.admin)
        for title in (
            "Sales Overview",
            "Top Selling Products",
            "Recent Sales",
            "Recent Purchases",
            "Low Stock Alerts",
            "Recent Stock Movements",
            "Your Stock",
        ):
            self.assertContains(page, title)
        self.assertEqual(list(page.context["recent_sales"]), [sale])
        self.assertEqual(list(page.context["recent_purchases"]), [purchase])
        self.assertEqual(
            page.context["recent_movements"][0]["text"], "1 Laptop Dell sold"
        )
        self.assertEqual([p.name for p in page.context["attention"]], ["Cable", "Mouse"])
        units = {w.name: w.units for w in page.context["warehouses"]}
        self.assertEqual(units, {"Main warehouse": 19, "Shop": 3})

    def test_quick_actions_by_role(self):
        make_product(self.admin)
        everything = [
            "Add Product",
            "Record Sale",
            "Receive Stock",
            "Add Purchase",
            "Transfer Stock",
            "Add Supplier",
            "View Reports",
        ]
        for user, labels in (
            (self.admin, everything),
            (self.manager, [label for label in everything if label != "Record Sale"]),
            (self.staff, ["Record Sale", "Add Customer", "View Products"]),
        ):
            actions = self.open(user).context["actions"]
            with self.subTest(user.role):
                self.assertEqual([label for label, _, _ in actions], labels)
                for label, url, _ in actions:
                    self.assertEqual(self.client.get(url).status_code, 200, label)

    def test_sales_total_change_and_series(self):
        product = make_product(self.admin)
        sell(self.staff, (product, 2, "100"))
        sell(self.staff, (product, 1, "50.50"), days_ago=2)
        sell(self.staff, (product, 1, "200"), days_ago=8)
        sell(self.staff, (product, 1, "999"), days_ago=20)
        sales = self.sales(self.manager)
        self.assertEqual(sales["total"], Decimal("250.50"))
        self.assertEqual((sales["count"], sales["change"]), (2, 25))
        series = self.series(self.manager)
        self.assertEqual([day["amount"] for day in series], [0, 0, 0, 0, 50.5, 0, 200])
        self.assertEqual(series[-1]["text"], "$200")

        month = self.sales(self.manager, 30)
        self.assertEqual(month["total"], Decimal("1449.50"))
        self.assertEqual(len(self.series(self.manager, 30)), 30)
        # Nothing was sold before that, so there is nothing to compare with.
        self.assertIsNone(month["change"])

    def test_earlier_period_stops_at_the_same_time_of_day(self):
        product = make_product(self.admin)
        noon = datetime(2026, 6, 15, 12, tzinfo=ZoneInfo("UTC"))
        for when, amount in (
            (noon - timedelta(hours=1), "100"),
            (noon - timedelta(days=7, hours=1), "80"),
            (noon - timedelta(days=7) + timedelta(hours=1), "500"),
        ):
            sell(self.staff, (product, 1, amount), created_at=when)
        with mock.patch("django.utils.timezone.now", return_value=noon):
            sales = sales_figures(SaleLine.objects.all(), 7)
        self.assertEqual((sales["total"], sales["change"]), (100, 25))

    def test_todays_sales_against_yesterday(self):
        product = make_product(self.admin)
        noon = datetime(2026, 6, 15, 12, tzinfo=ZoneInfo("UTC"))
        for hours, amount in ((1, "150"), (25, "100"), (23, "999"), (49, "70")):
            sell(
                self.staff,
                (product, 1, amount),
                created_at=noon - timedelta(hours=hours),
            )
        with (
            override_settings(TIME_ZONE="UTC"),
            mock.patch("django.utils.timezone.now", return_value=noon),
        ):
            sales = sales_figures(SaleLine.objects.all(), 1)
        # What was sold yesterday after noon does not count yet.
        self.assertEqual((sales["total"], sales["count"], sales["change"]), (150, 1, 50))

    def test_todays_sales_card(self):
        product = make_product(self.admin)
        sell(self.staff, (product, 1, "100"))
        sell(self.admin, (product, 1, "50"))
        sell(self.staff, (product, 1, "700"), days_ago=1)
        self.assertEqual(self.cards(self.admin)["today"], "$150")
        self.assertEqual(self.cards(self.manager)["today"], "$150")
        self.assertEqual(self.cards(self.staff)["today"], "$100")

    def test_net_profit(self):
        product = make_product(self.admin, cost="60")
        sell(self.staff, (product, 5, "100"))
        self.spend("120.50", days_ago=6)
        self.spend("30", category="water")
        self.spend("1000", days_ago=7)
        cards = self.cards(self.admin)
        self.assertEqual((cards["expenses"], cards["net_profit"]), ("$150.50", "$49.50"))
        self.assertContains(self.open(self.admin), "$150.50")
        month = self.cards(self.admin, days=30)
        self.assertEqual(month["net_profit"], "\N{MINUS SIGN}$950.50")
        for user in (self.manager, self.staff):
            page = self.open(user)
            for name in ("expenses", "net_profit"):
                self.assertNotIn(name, page.context["cards"])
            for hidden in ("Net profit", "150.50", "49.50", reverse("expense_list")):
                self.assertNotContains(page, hidden)

    def test_cards_open_the_same_figures(self):
        """The page behind a card covers the same dates, so its total agrees."""
        product = make_product(self.admin, cost="60")
        for days, price in ((0, "100"), (6, "90"), (7, "80"), (29, "70"), (30, "61")):
            sell(self.staff, (product, 1, price), days_ago=days)
            order(self.manager, (product, 1, price), receive=True, days_ago=days)
            self.spend(price[0], days_ago=days)
        totals = {
            "today": ("Amount", "Sales"),
            "sales": ("Amount", "Sales"),
            "purchases": ("Received",),
            "cost": ("Cost",),
            "gross_profit": ("Gross profit",),
            "expenses": ("Amount",),
            "net_profit": ("Amount",),
        }
        checked = 0
        for user in (self.admin, self.manager, self.staff):
            for days in (7, 30, 90):
                for name, card in self.open(user, days=days).context["cards"].items():
                    if name not in totals:
                        continue
                    with self.subTest(name, role=user.role, days=days):
                        table = self.client.get(card["url"]).context["table"]
                        labels = [x for x in totals[name] if x in table.totals]
                        found = table.totals[labels[0]]
                        self.assertEqual(money(found), card["value"])
                        checked += 1
        self.assertEqual(checked, 3 * (7 + 5 + 2))

    def test_profit_line(self):
        product = make_product(self.admin, cost="60")
        sell(self.staff, (product, 2, "100"))
        sell(self.staff, (product, 1, "45"), days_ago=1)
        for user in (self.admin, self.manager):
            series = self.series(user)
            self.assertEqual([day["profit"] for day in series[-2:]], [-15, 80])
            self.assertEqual(series[-2]["profit_text"], "\N{MINUS SIGN}$15")
            self.assertContains(self.open(user), "Gross profit")
        page = self.open(self.staff)
        self.assertNotContains(page, "profit")
        self.assertNotIn("profit", page.context["series"][0])

    def test_top_products(self):
        names = ("Laptop", "Desk", "Chair", "Mouse", "Cable", "Lamp")
        products = [make_product(self.admin, name) for name in names]
        for number, product in enumerate(products, start=1):
            sell(self.staff, (product, number, "10"))
        sell(self.admin, (products[0], 1, "500"))
        sell(self.staff, (products[1], 1, "900"), days_ago=10)
        returned = sell(self.admin, (make_product(self.admin, "Returned"), 1, "9999"))
        services.return_sale(
            returned, {returned.lines.get().pk: 1}, user=self.admin, reason="Faulty"
        )

        def top(user, days=7):
            rows = self.open(user, days=days).context["top_products"]
            return [(row["name"], row["units"], row["revenue"]) for row in rows]

        self.assertEqual(
            top(self.admin),
            [
                ("Laptop", 2, 510),
                ("Lamp", 6, 60),
                ("Cable", 5, 50),
                ("Mouse", 4, 40),
                ("Chair", 3, 30),
            ],
        )
        self.assertEqual(top(self.manager, 30)[0], ("Desk", 3, 920))
        # Staff see what they sold themselves.
        self.assertEqual(top(self.staff)[0], ("Lamp", 6, 60))
        self.assertNotIn("Laptop", [name for name, _, _ in top(self.staff)])
        url = self.open(self.manager).context["top_products_url"]
        rows = self.client.get(url).context["table"].rows
        self.assertEqual(rows[0]["name"], "Laptop")
        self.assertFalse(self.open(self.staff).context["top_products_url"])

    @override_settings(TIME_ZONE="Africa/Mogadishu")
    def test_days_follow_the_local_time_zone(self):
        product = make_product(self.admin)
        # 22:30 UTC on the 14th is already 01:30 on the 15th in Mogadishu.
        late = datetime(2026, 6, 14, 22, 30, tzinfo=ZoneInfo("UTC"))
        sell(self.staff, (product, 1, "100"), created_at=late)
        with mock.patch(
            "django.utils.timezone.now", return_value=late + timedelta(hours=8)
        ):
            sales = sales_figures(SaleLine.objects.all(), 1)
            day = late.astimezone(ZoneInfo("Africa/Mogadishu")).date()
            series = daily_sales(SaleLine.objects.all(), day, day)
        self.assertEqual(sales["total"], 100)
        self.assertEqual(series[0]["date"], "Mon, Jun 15, 2026")
        self.assertEqual(series[0]["amount"], 100)

    def test_staff_only_see_their_own_sales(self):
        product = make_product(self.admin, cost="612.34")
        sell(self.staff, (product, 1, "100"))
        sell(self.admin, (product, 1, "4321"))
        page = self.open(self.staff)
        self.assertEqual(page.context["sales"]["total"], 100)
        self.assertContains(page, "Your Sales")
        for hidden in ("4,321", "Ada Admin", "612.34", "ross profit", "tock value", "Purchases"):
            self.assertNotContains(page, hidden)
        self.assertEqual(len(page.context["recent_sales"]), 1)
        self.assertEqual(self.sales(self.admin)["total"], 4421)
        self.assertEqual(self.sales(self.manager)["total"], 4421)

    def test_unpaid_sales_are_counted(self):
        product = make_product(self.admin)
        sell(self.staff, (product, 1, "100"), paid=False)
        self.assertContains(self.open(self.admin), "1 sale not paid yet")
        services.mark_paid(Sale.objects.get(), method="cash")
        self.assertContains(self.open(self.admin), "0 sales not paid yet")

    def test_unknown_period_falls_back_to_a_week(self):
        for days in ("", "abc", "9999", "-7"):
            self.assertEqual(self.sales(self.admin, days)["days"], 7)


class NewStoreTests(TestCase):
    """What the dashboard shows until the store has its first sale."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()
        cls.manager = make_user("m@example.com", role=Role.MANAGER)
        cls.staff = make_user("s@example.com")

    def open(self, user):
        self.client.force_login(user)
        return self.client.get(HOMES[user.role])

    def assertStep(self, user, number, button):
        """Step ``number`` is the first open one, with the only button."""
        page = self.open(user)
        steps = page.context["steps"]
        self.assertEqual([bool(step.get("is_current")) for step in steps].index(True), number)
        self.assertContains(page, "sfd-cta", 1 if button else 0)
        self.assertContains(page, f"{sum(bool(s['done']) for s in steps)} of 4 steps done")
        if button:
            self.assertContains(page, f'<a class="sfd-cta" href="{button}">')
            self.assertEqual(self.client.get(button).status_code, 200)
        return page

    def test_steps_follow_the_records(self):
        self.assertStep(self.admin, 0, reverse("product_add"))
        rice = make_product(self.admin, "Rice", 0)
        page = self.assertStep(self.admin, 1, reverse("supplier_add"))
        self.assertContains(page, "Done. Rice is in your list.")
        self.assertContains(page, "Rice has 0 units now.")
        purchase = order(self.admin, (rice, 5, "10"))
        self.assertStep(self.admin, 2, reverse("purchase_list") + "?status=awaiting")
        services.receive_purchase(purchase, {purchase.lines.get().pk: 5}, user=self.admin)
        page = self.assertStep(self.admin, 3, reverse("sale_add"))
        self.assertContains(page, "Done. You have 5 units in stock.")
        # The view with figures starts with the first sale.
        sell(self.staff, (rice, 1, "20"))
        for user in (self.admin, self.manager, self.staff):
            page = self.open(user)
            self.assertIsNone(page.context["steps"])
            self.assertNotContains(page, "Get your store ready")
            self.assertContains(page, "Recent Sales")

    def test_a_later_step_can_be_done_first(self):
        make_product(self.admin, "Rice", 40)
        page = self.assertStep(self.admin, 1, reverse("supplier_add"))
        self.assertContains(page, "2 of 4 steps done")

    def test_receiving_starts_an_order_when_none_is_waiting(self):
        rice = make_product(self.admin, "Rice", 0)
        Supplier.objects.create(name="Secret Foods")
        button = reverse("purchase_add") + f"?product={rice.pk}"
        self.assertStep(self.admin, 2, button)
        self.assertStep(self.manager, 2, button)
        page = self.assertStep(self.staff, 2, None)
        self.assertNotContains(page, "Secret Foods")
        self.assertContains(page, "An inventory manager or administrator does this.")

    def test_managers_do_not_record_sales(self):
        order(self.admin, (make_product(self.admin, "Rice", 0), 5, "10"), receive=True)
        page = self.assertStep(self.manager, 3, None)
        self.assertNotContains(page, reverse("sale_add"))
        self.assertStep(self.staff, 3, reverse("sale_add"))


class StoreTests(TestCase):
    """The chart, the boxes and the lists of a store with sales."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()
        cls.rice = make_product(cls.admin, "Rice", 500, price="20", cost="14")
        sell(cls.admin, (cls.rice, 1, "20"))

    def open(self, **query):
        self.client.force_login(self.admin)
        return self.client.get(HOMES[Role.ADMINISTRATOR], query)

    def test_scale_ends_just_above_the_highest_day(self):
        for highest, top in (
            (0, 1),
            (0.4, 0.4),
            (3, 3),
            (7, 8),
            (935, 1000),
            (1000, 1000),
            (1001, 1200),
            (2165, 2500),
            (68000, 80000),
        ):
            self.assertAlmostEqual(scale_top(highest), top, msg=highest)

    def test_columns_are_cost_and_gross_profit(self):
        sell(self.admin, (self.rice, 10, "30"), days_ago=1)
        # Sold below cost: the whole column is cost.
        sell(self.admin, (self.rice, 10, "10"), days_ago=2)
        chart = self.open().context["chart"]
        self.assertEqual(chart["scale"], ["$300", "$150", "$0"])
        heights = [(c["cost_height"], c["gross_height"]) for c in chart["columns"][-3:]]
        self.assertEqual(heights, [("33.33", "0.00"), ("46.67", "53.33"), ("4.67", "2.00")])
        self.assertEqual([c["is_best"] for c in chart["columns"][-3:]], [False, True, False])
        self.assertEqual(chart["columns"][-1]["label"], "Today")
        self.assertContains(self.open(), "\N{MINUS SIGN}$40 gross profit")

    def test_long_periods_have_fewer_dates(self):
        for days, labels in ((7, 7), (30, 5), (90, 5)):
            columns = self.open(days=days).context["chart"]["columns"]
            self.assertEqual(len(columns), days)
            self.assertEqual(sum(c["has_label"] for c in columns), labels)

    def test_large_amounts_are_short_beside_the_chart(self):
        day = {"label": "Mon", "date": "Mon", "text": ""}
        for amount, scale in (
            (450_000, ["$500K", "$250K", "$0"]),
            (1_100_000, ["$1.20M", "$0.60M", "$0"]),
        ):
            chart = sales_chart([{**day, "amount": amount}])
            self.assertEqual(chart["scale"], scale)

    def test_one_box_per_product_up_to_24(self):
        make_product(self.admin, "Salt", 5, reorder_level=10)
        for number in range(22):
            make_product(self.admin, f"Item {number}", 0)
        page = self.open()
        statuses = [
            box["product"].stock_status for box in page.context["boxes"]["products"]
        ]
        self.assertEqual(statuses, ["in", "low", *["out"] * 22])
        self.assertContains(page, "<use ", 24)
        text = "products: 1 well stocked, 1 low, 22 out of stock"
        self.assertContains(page, f"24 {text}")
        make_product(self.admin, "One more", 0)
        page = self.open()
        self.assertNotContains(page, "<use ")
        self.assertContains(page, "25 products: 1 well stocked, 1 low, 23 out of stock")

    def test_a_transfer_is_one_line(self):
        shop = Warehouse.objects.create(name="Shop store")
        stock.transfer(
            source=Warehouse.default(),
            destination=shop,
            lines=[{"product": self.rice, "quantity": 15}],
            user=self.admin,
        )
        page = self.open()
        rows = page.context["recent_movements"]
        self.assertEqual(
            [row["text"] for row in rows],
            ["15 Rice moved", "1 Rice sold", "500 Rice added as opening stock"],
        )
        self.assertEqual(rows[0]["place"], "Main warehouse to Shop store")
        self.assertEqual(rows[0]["url"], Transfer.objects.get().get_absolute_url())

    def test_empty_lists_say_so(self):
        page = self.open()
        self.assertContains(page, "No purchases yet.")
        self.assertContains(page, "Every product is above its low stock level.")
        Sale.objects.update(created_at=timezone.now() - timedelta(days=40))
        page = self.open()
        self.assertContains(page, "No sales in the last 7 days.", 2)
        self.assertNotContains(page, "sfd-cols")


class SidebarTests(TestCase):
    def test_sidebar_on_every_kind_of_page(self):
        admin = make_admin()
        self.client.force_login(admin)
        for name, label in (
            ("dashboard_admin", "Dashboard"),
            ("product_add", "Products"),
            ("report_index", "Reports &amp; Analytics"),
        ):
            page = self.client.get(reverse(name))
            with self.subTest(name):
                self.assertContains(page, 'aria-current="page"', 1)
                self.assertContains(page, f'title="{label}" aria-current="page"')
                self.assertContains(page, "Ada Admin")
                self.assertContains(page, "Administrator")
        self.assertContains(
            page, f'<form method="post" action="{reverse("account_logout")}">'
        )

    def test_people_only_get_the_groups_they_can_use(self):
        self.client.force_login(make_user("s@example.com"))
        page = self.client.get(HOMES[Role.STAFF])
        self.assertContains(page, "<summary>Stock</summary>")
        self.assertNotContains(page, "<summary>Manage</summary>")


class WhenTests(TestCase):
    @override_settings(TIME_ZONE="UTC")
    def test_recent_moments_in_words(self):
        now = datetime(2026, 6, 15, 15, 20, tzinfo=ZoneInfo("UTC"))
        with mock.patch("django.utils.timezone.now", return_value=now):
            for moment, words in (
                (now, ("Today, 3:20 PM", "Today", "today 3:20 PM")),
                (now - timedelta(days=1), ("Yesterday", "Yesterday", "yesterday")),
                (now - timedelta(days=5), ("Jun 10",) * 3),
                (now - timedelta(days=365), ("Jun 15, 2025",) * 3),
            ):
                found = (when(moment), when(moment, "day"), when(moment, "sentence"))
                self.assertEqual(found, words)
