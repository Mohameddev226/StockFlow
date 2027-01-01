"""Who can open what, checked for every address in the application."""

import logging
import re

from django.test import TestCase
from django.urls import URLPattern, get_resolver, reverse

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_admin, make_user
from apps.expenses.models import Expense
from apps.inventory.models import Category, Unit, Warehouse
from apps.inventory.stock import transfer
from apps.reports.reports import REPORTS
from apps.trading.models import Customer, Supplier

from .testing import main_warehouse, make_product, order, sell

ADMIN, MANAGER, STAFF = Role.ADMINISTRATOR, Role.MANAGER, Role.STAFF
EVERYONE = {ADMIN, MANAGER, STAFF}
STOCK_TEAM = {ADMIN, MANAGER}
SALES_TEAM = {ADMIN, STAFF}

ALLOWED = {
    "dashboard_admin": {ADMIN},
    "dashboard_inventory": STOCK_TEAM,
    "dashboard_sales": SALES_TEAM,
    "products": EVERYONE,
    "product_detail": EVERYONE,
    "product_add": STOCK_TEAM,
    "product_edit": STOCK_TEAM,
    "product_delete": STOCK_TEAM,
    "product_import": STOCK_TEAM,
    "product_import_template": STOCK_TEAM,
    "category_list": STOCK_TEAM,
    "category_add": STOCK_TEAM,
    "category_edit": STOCK_TEAM,
    "category_delete": STOCK_TEAM,
    "unit_list": STOCK_TEAM,
    "unit_add": STOCK_TEAM,
    "unit_edit": STOCK_TEAM,
    "unit_delete": STOCK_TEAM,
    "warehouse_list": STOCK_TEAM,
    "warehouse_add": STOCK_TEAM,
    "warehouse_edit": STOCK_TEAM,
    "warehouse_delete": STOCK_TEAM,
    "stock_list": STOCK_TEAM,
    "stock_movements": STOCK_TEAM,
    "transfer_list": STOCK_TEAM,
    "transfer_add": STOCK_TEAM,
    "transfer_detail": STOCK_TEAM,
    "adjustment_add": STOCK_TEAM,
    "supplier_list": STOCK_TEAM,
    "supplier_add": STOCK_TEAM,
    "supplier_edit": STOCK_TEAM,
    "supplier_delete": STOCK_TEAM,
    "purchase_list": STOCK_TEAM,
    "purchase_add": STOCK_TEAM,
    "purchase_detail": STOCK_TEAM,
    "purchase_receive": STOCK_TEAM,
    "purchase_close": STOCK_TEAM,
    "purchase_return": STOCK_TEAM,
    "customer_list": SALES_TEAM,
    "customer_add": SALES_TEAM,
    "customer_edit": SALES_TEAM,
    "customer_delete": SALES_TEAM,
    "sale_list": SALES_TEAM,
    "sale_add": SALES_TEAM,
    "sale_detail": SALES_TEAM,
    "sale_pay": SALES_TEAM,
    "sale_invoice": SALES_TEAM,
    "sale_receipt": SALES_TEAM,
    "sale_return": {ADMIN},
    "returns": STOCK_TEAM,
    "return_add": STOCK_TEAM,
    "return_list": {ADMIN},
    "return_supplier_list": STOCK_TEAM,
    "expense_list": {ADMIN},
    "expense_add": {ADMIN},
    "expense_edit": {ADMIN},
    "expense_delete": {ADMIN},
    "report_index": STOCK_TEAM,
    "report": STOCK_TEAM,
    "user_access": {ADMIN},
    "user_add": {ADMIN},
    "user_review": {ADMIN},
    "audit_list": {ADMIN},
    "settings": {ADMIN},
}
POST_ONLY = {"purchase_close", "sale_pay", "user_review"}
# Public pages, plus allauth's own and the dashboard address that only redirects.
OPEN = {"home", "home_live", "contact", "terms", "dashboard"}

MENU = {
    ADMIN: [
        "Dashboard",
        "Products",
        "Categories",
        "Units",
        "Inventory Management",
        "Warehouses",
        "Suppliers",
        "Purchases",
        "Customers",
        "Sales",
        "Returns",
        "Expenses",
        "Reports & Analytics",
        "User Management",
        "Audit Logs",
        "Settings",
    ],
    MANAGER: [
        "Dashboard",
        "Products",
        "Categories",
        "Units",
        "Inventory Management",
        "Warehouses",
        "Suppliers",
        "Purchases",
        "Returns",
        "Reports & Analytics",
    ],
    STAFF: ["Dashboard", "Products", "Customers", "Sales"],
}


def url_names(patterns):
    for pattern in patterns:
        if isinstance(pattern, URLPattern):
            yield pattern.name
        elif pattern.app_name != "admin":
            yield from url_names(pattern.url_patterns)


class AccessTests(TestCase):
    """The server decides, whatever the menus show."""

    allowed, menu = ALLOWED, MENU
    net_profit = {ADMIN}

    @classmethod
    def setUpTestData(cls):
        cls.users = {
            ADMIN: make_admin(),
            MANAGER: make_user("m@example.com", role=MANAGER),
            STAFF: make_user("s@example.com"),
        }
        admin, staff = cls.users[ADMIN], cls.users[STAFF]
        product = make_product(admin)
        shop = Warehouse.objects.create(name="Shop")
        moved = transfer(
            source=main_warehouse(),
            destination=shop,
            lines=[{"product": product, "quantity": 5}],
            user=admin,
        )
        sale = sell(staff, (product, 2, "850"))
        purchase = order(admin, (product, 3, "600"))
        received = order(admin, (product, 3, "600"), receive=True)
        cls.keys = {
            "product": product.pk,
            "category": Category.objects.create(name="Electronics").pk,
            "unit": Unit.objects.first().pk,
            "warehouse": shop.pk,
            "transfer": moved.pk,
            "supplier": Supplier.objects.get().pk,
            "customer": Customer.objects.create(name="Amal").pk,
            "purchase": purchase.pk,
            "purchase_return": received.pk,
            "sale": sale.pk,
            "user": staff.pk,
            "expense": Expense.objects.create(
                category="rent", amount=450, created_by=admin
            ).pk,
        }

    def setUp(self):
        # Hundreds of expected refusals would fill the screen.
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def address(self, name):
        if name == "report":
            return reverse(name, args=["sales"])
        for arguments in ([], [self.keys.get(name) or self.keys.get(name.split("_")[0])]):
            try:
                return reverse(name, args=arguments)
            except Exception:
                continue
        self.fail(f"No address for {name}")

    def test_no_address_is_forgotten(self):
        """A new page has to be added to the list above, with its roles."""
        ours = {
            name
            for name in url_names(get_resolver().url_patterns)
            if name and not re.match(r"account_|socialaccount_|google_", name)
        }
        self.assertEqual(ours - OPEN, set(self.allowed))

    def test_visitors_have_to_sign_in(self):
        for name in self.allowed:
            with self.subTest(name):
                url = self.address(name)
                call = self.client.post if name in POST_ONLY else self.client.get
                self.assertRedirects(call(url), f"{reverse('account_login')}?next={url}")

    def test_every_address_for_every_role(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            for name, roles in self.allowed.items():
                with self.subTest(name, role=role):
                    url = self.address(name)
                    if name in POST_ONLY:
                        if role not in roles:
                            self.assertEqual(self.client.post(url).status_code, 403)
                        else:
                            self.assertEqual(self.client.get(url).status_code, 405)
                        continue
                    status = self.client.get(url).status_code
                    if role in roles:
                        self.assertIn(status, (200, 302) if name == "returns" else (200,))
                    else:
                        self.assertEqual(status, 403)

    def test_refused_roles_cannot_post_either(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            for name, roles in self.allowed.items():
                if role not in roles:
                    with self.subTest(name, role=role):
                        response = self.client.post(self.address(name), {"name": "X"})
                        self.assertEqual(response.status_code, 403)

    def test_every_report_opens(self):
        for role in self.allowed["report"]:
            self.client.force_login(self.users[role])
            for slug in REPORTS:
                with self.subTest(slug, role=role):
                    page = self.client.get(reverse("report", args=[slug]))
                    refused = slug == "net-profit" and role not in self.net_profit
                    self.assertEqual(page.status_code, 403 if refused else 200)
        self.assertEqual(self.client.get("/reports/nothing/").status_code, 404)

    def test_menu_shows_only_what_the_role_can_open(self):
        for role, labels in self.menu.items():
            self.client.force_login(self.users[role])
            page = self.client.get(reverse("dashboard"), follow=True)
            menu = page.context["navigation"]
            with self.subTest(role):
                self.assertEqual([item["label"] for item in menu], labels)
                self.assertEqual([i["label"] for i in menu if i["current"]], ["Dashboard"])
                for item in menu:
                    opened = self.client.get(item["url"], follow=True)
                    self.assertEqual(opened.status_code, 200, item["url"])

    def test_pages_only_link_to_what_the_role_can_open(self):
        """Follow every link on every page, for each role."""
        for role, user in self.users.items():
            self.client.force_login(user)
            checked = set()
            for name, roles in self.allowed.items():
                if role not in roles or name in POST_ONLY:
                    continue
                page = self.client.get(self.address(name), follow=True)
                if "text/html" not in page["Content-Type"]:
                    continue
                links = re.findall(r'<a [^>]*?href="(/[^"#]*)', page.content.decode())
                for link in {link.replace("&amp;", "&") for link in links} - checked:
                    checked.add(link)
                    with self.subTest(role=role, page=name, link=link):
                        opened = self.client.get(link, follow=True)
                        self.assertEqual(opened.status_code, 200)
            self.assertGreater(len(checked), 10)
