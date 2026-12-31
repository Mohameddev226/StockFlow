from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_user
from apps.audit.models import AuditLog
from apps.core.testing import (
    levels,
    line_data,
    main_warehouse,
    make_product,
    read_xlsx,
    sell,
    stock_of,
)

from . import importing
from .models import Category, Product, StockLevel, StockMovement, Transfer, Unit, Warehouse
from .stock import Entry, Kind, NotEnoughStock, StockError, post


class ManagerTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = make_user("m@example.com", role=Role.MANAGER)
        cls.main = main_warehouse()

    def setUp(self):
        self.client.force_login(self.manager)

    def names(self, page, **query):
        rows = self.client.get(reverse(page), query).context["object_list"]
        return [str(row) for row in rows]


class ProductTests(ManagerTestCase):
    def add(self, **data):
        return self.client.post(
            reverse("product_add"),
            {
                "name": "Laptop Dell",
                "sku": "lap-001",
                "unit": Unit.objects.get(name="Piece").pk,
                "price": "850",
                "cost": "600",
                "reorder_level": "10",
                "opening_stock": "50",
                "warehouse": self.main.pk,
                **data,
            },
            follow=True,
        )

    def test_add_with_opening_stock(self):
        category = Category.objects.create(name="Electronics")
        page = self.add(barcode="6291041500213", category=category.pk)
        self.assertContains(page, "Laptop Dell was added.")
        product = Product.objects.with_stock().get()
        self.assertEqual((product.sku, product.barcode), ("LAP-001", "6291041500213"))
        self.assertEqual((product.stock, product.category), (50, category))
        movement = product.movements.get()
        self.assertEqual((movement.kind, movement.balance), ("opening", 50))
        self.assertEqual((movement.created_by, movement.unit_cost), (self.manager, 600))

    def test_add_without_stock(self):
        self.add(opening_stock="0")
        self.assertEqual(Product.objects.with_stock().get().stock_status, "out")
        self.assertFalse(StockMovement.objects.exists())

    def test_mistakes_are_refused(self):
        self.add(barcode="123")
        self.assertContains(self.add(sku="LAP-001"), "already uses this SKU")
        self.assertContains(self.add(sku="NEW", barcode="123"), "already uses this barcode")
        for data in (
            {"price": "-1"},
            {"price": "abc"},
            {"price": "1.999"},
            {"cost": "-1"},
            {"opening_stock": "-5"},
            {"opening_stock": "1.5"},
            {"name": " "},
            {"unit": ""},
        ):
            with self.subTest(data):
                self.assertEqual(self.add(sku="NEW", **data).status_code, 200)
        self.assertEqual(Product.objects.count(), 1)

    def test_edit_keeps_stock(self):
        self.add()
        product = Product.objects.get()
        self.client.post(
            reverse("product_edit", args=[product.pk]),
            {
                "name": "Laptop",
                "sku": "LAP-001",
                "unit": product.unit_id,
                "price": "800",
                "cost": "600",
                "reorder_level": "60",
                "is_active": "on",
            },
        )
        product = Product.objects.with_stock().get()
        self.assertEqual((product.name, product.price), ("Laptop", 800))
        self.assertEqual((product.stock, product.stock_status), (50, "low"))

    def test_search_status_and_counts(self):
        electronics = Category.objects.create(name="Electronics")
        accessories = Category.objects.create(name="Accessories")
        make_product(self.manager, "Laptop Dell", 11, category=electronics, barcode="111")
        make_product(self.manager, "Wireless Mouse", 10, category=accessories)
        make_product(self.manager, "USB Cable", 0, category=accessories)
        make_product(self.manager, "Old Phone", 5, is_active=False)

        def names(**query):
            return self.names("products", **query)

        self.assertEqual(names(), ["Laptop Dell", "USB Cable", "Wireless Mouse"])
        self.assertEqual(names(stock="in"), ["Laptop Dell"])
        self.assertEqual(names(stock="low"), ["Wireless Mouse"])
        self.assertEqual(names(stock="out"), ["USB Cable"])
        self.assertEqual(names(stock="inactive"), ["Old Phone"])
        self.assertEqual(names(category=electronics.pk), ["Laptop Dell"])
        self.assertEqual(names(q="accessories"), ["USB Cable", "Wireless Mouse"])
        self.assertEqual(names(q="usb-c", stock="out"), ["USB Cable"])
        self.assertEqual(names(q="111"), ["Laptop Dell"])
        for odd in ({"stock": "nonsense"}, {"category": "x"}, {"q": "\x00laptop"}):
            with self.subTest(odd):
                self.assertEqual(self.client.get(reverse("products"), odd).status_code, 200)
        counts = Product.objects.active().stock_counts()
        self.assertEqual((counts["total"], counts["units"]), (3, 21))
        self.assertEqual((counts["in"], counts["low"], counts["out"]), (1, 1, 1))
        self.assertEqual(counts["value"], 21 * 600)

    def test_names_are_escaped(self):
        make_product(self.manager, "<script>alert(1)</script>", sku="X")
        for url in (reverse("products"), reverse("sale_add"), reverse("transfer_add")):
            page = self.client.get(url)
            self.assertNotContains(page, "<script>alert(1)", status_code=page.status_code)

    def test_pages_keep_the_search(self):
        for number in range(26):
            make_product(self.manager, f"Cable {number}", 1)
        page = self.client.get(reverse("products"), {"q": "cable", "stock": "low"})
        self.assertContains(page, "?q=cable&amp;stock=low&amp;page=2")

    def test_products_with_history_cannot_be_deleted(self):
        used = make_product(self.manager, "Used", 5)
        unused = make_product(self.manager, "Unused", 0)
        for product in (used, unused):
            self.client.post(reverse("product_delete", args=[product.pk]))
        self.assertEqual(Product.objects.get(), used)

    def test_staff_see_stock_but_no_costs(self):
        product = make_product(self.manager, cost=Decimal("612.34"))
        self.client.force_login(make_user("s@example.com"))
        for url in (reverse("products"), product.get_absolute_url()):
            page = self.client.get(url)
            self.assertContains(page, "$850")
            self.assertNotContains(page, "612.34")
        rows = read_xlsx(self.client.get(reverse("products"), {"format": "xlsx"}))
        self.assertNotIn("Cost", rows[0])


class SetupTests(ManagerTestCase):
    """Categories, units and warehouses."""

    def test_add_edit_and_delete(self):
        for kind, model, data in (
            ("category", Category, {"name": "Furniture"}),
            ("unit", Unit, {"name": "Carton", "abbreviation": "ctn"}),
            ("warehouse", Warehouse, {"name": "Shop", "is_active": "on"}),
        ):
            with self.subTest(kind):
                self.client.post(reverse(f"{kind}_add"), data)
                item = model.objects.get(name=data["name"])
                again = self.client.post(
                    reverse(f"{kind}_add"), {**data, "name": data["name"].lower()}
                )
                self.assertContains(again, "already in use")
                self.client.post(
                    reverse(f"{kind}_edit", args=[item.pk]), {**data, "name": "Renamed"}
                )
                item.refresh_from_db()
                self.assertEqual(item.name, "Renamed")
                self.assertContains(self.client.get(reverse(f"{kind}_list")), "Renamed")
                self.client.post(reverse(f"{kind}_delete", args=[item.pk]))
                self.assertFalse(model.objects.filter(pk=item.pk).exists())

    def test_items_in_use_cannot_be_deleted(self):
        category = Category.objects.create(name="Electronics")
        product = make_product(self.manager, category=category)
        for kind, item in (
            ("category", category),
            ("unit", product.unit),
            ("warehouse", self.main),
        ):
            with self.subTest(kind):
                page = self.client.post(
                    reverse(f"{kind}_delete", args=[item.pk]), follow=True
                )
                self.assertContains(page, "is used by other records")
        self.assertTrue(Category.objects.exists() and Warehouse.objects.exists())

    def test_a_warehouse_with_stock_stays_open(self):
        shop = Warehouse.objects.create(name="Shop")
        make_product(self.manager, stock=5, warehouse=shop)
        url = reverse("warehouse_edit", args=[shop.pk])
        self.assertContains(self.client.post(url, {"name": "Shop"}), "still has stock")

    def test_the_last_warehouse_stays_open(self):
        url = reverse("warehouse_edit", args=[self.main.pk])
        page = self.client.post(url, {"name": "Main warehouse"})
        self.assertContains(page, "At least one warehouse has to stay open.")


class StockTests(ManagerTestCase):
    """The rules inside stock.post(), which every module uses."""

    def post(self, product, quantity, cost=None, kind=Kind.ADJUSTMENT, warehouse=None):
        entry = Entry(product, warehouse or self.main, quantity, cost and Decimal(cost))
        return post(kind=kind, entries=[entry], user=self.manager)[0]

    def test_average_cost(self):
        product = make_product(self.manager, stock=10, cost="100")
        for quantity, cost, average in (
            (10, "200", "150"),
            (1, "0.01", "142.8576"),
        ):
            self.post(product, quantity, cost, Kind.PURCHASE)
            product.refresh_from_db()
            self.assertEqual(product.cost, Decimal(average))
        # Taking goods out leaves the average as it was.
        self.post(product, -20)
        product.refresh_from_db()
        self.assertEqual(product.cost, Decimal("142.8576"))
        # An empty shelf starts again at the new price.
        self.post(product, -1)
        self.post(product, 5, "80", Kind.PURCHASE)
        product.refresh_from_db()
        self.assertEqual(product.cost, 80)

    def test_unknown_cost_is_not_averaged(self):
        product = make_product(self.manager, stock=10, cost="0")
        self.post(product, 10, "50", Kind.PURCHASE)
        product.refresh_from_db()
        self.assertEqual(product.cost, 50)

    def test_nothing_is_saved_when_one_line_fails(self):
        plenty = make_product(self.manager, "Plenty", 50)
        few = make_product(self.manager, "Few", 1)
        with self.assertRaisesMessage(NotEnoughStock, "Only 1 of Few in Main warehouse."):
            post(
                kind=Kind.SALE,
                entries=[Entry(plenty, self.main, -5), Entry(few, self.main, -2)],
                user=self.manager,
            )
        self.assertEqual(levels(), {("Plenty", "Main warehouse"): 50, ("Few", "Main warehouse"): 1})

    def test_closed_warehouses_take_no_stock(self):
        product = make_product(self.manager)
        closed = Warehouse.objects.create(name="Old", is_active=False)
        with self.assertRaisesMessage(StockError, "Old is closed."):
            self.post(product, 5, warehouse=closed)

    def test_the_database_refuses_impossible_values(self):
        product = make_product(self.manager, stock=5)
        level = StockLevel.objects.get()

        def movement(kind, quantity, balance=1):
            return lambda: StockMovement.objects.create(
                product=product,
                warehouse=self.main,
                kind=kind,
                quantity=quantity,
                balance=balance,
                unit_cost=1,
                created_by=self.manager,
            )

        def negative_level():
            level.quantity = -1
            level.save()

        for name, attempt in {
            "level below zero": negative_level,
            "sale that adds": movement("sale", 5),
            "purchase that takes": movement("purchase", -5),
            "adjustment of zero": movement("adjustment", 0),
            "balance below zero": movement("adjustment", -1, -1),
        }.items():
            with self.subTest(name), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    attempt()

    def test_levels_always_match_the_movements(self):
        product = make_product(self.manager, stock=20)
        shop = Warehouse.objects.create(name="Shop")
        self.post(product, -3)
        self.post(product, 4, warehouse=shop)
        for level in StockLevel.objects.all():
            movements = StockMovement.objects.filter(
                product=product, warehouse=level.warehouse
            )
            self.assertEqual(level.quantity, sum(m.quantity for m in movements))
            self.assertEqual(level.quantity, movements.first().balance)


class TransferTests(ManagerTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.shop = Warehouse.objects.create(name="Shop")
        cls.laptop = make_product(cls.manager, stock=10)
        cls.mouse = make_product(cls.manager, "Mouse", 30, cost="5")

    def transfer(self, *lines, **data):
        return self.client.post(
            reverse("transfer_add"),
            {
                "source": self.main.pk,
                "destination": self.shop.pk,
                **line_data(*lines),
                **data,
            },
            follow=True,
        )

    def test_both_warehouses_change(self):
        value = Product.objects.stock_counts()["value"]
        page = self.transfer(
            {"product": self.laptop, "quantity": 4}, {"product": self.mouse, "quantity": 30}
        )
        self.assertContains(page, "Both warehouses are up to date.")
        self.assertEqual(
            levels(),
            {
                ("Laptop Dell", "Main warehouse"): 6,
                ("Laptop Dell", "Shop"): 4,
                ("Mouse", "Shop"): 30,
            },
        )
        document = Transfer.objects.get()
        self.assertEqual(document.lines.count(), 2)
        self.assertEqual(
            StockMovement.objects.filter(reference=document.number).count(), 4
        )
        # Moving goods changes neither the total nor what they are worth.
        self.assertEqual(stock_of(self.laptop), 10)
        self.assertEqual(Product.objects.stock_counts()["value"], value)
        self.assertTrue(AuditLog.objects.filter(subject__contains="TRF-").exists())

    def test_too_much_changes_nothing(self):
        page = self.transfer(
            {"product": self.mouse, "quantity": 5}, {"product": self.laptop, "quantity": 11}
        )
        self.assertContains(page, "Only 10 in Main warehouse.")
        self.assertFalse(Transfer.objects.exists())
        self.assertEqual(stock_of(self.mouse, self.shop), 0)

    def test_mistakes_are_refused(self):
        line = {"product": self.laptop, "quantity": 1}
        page = self.transfer(line, destination=self.main.pk)
        self.assertContains(page, "Choose a different warehouse.")
        self.assertContains(self.transfer(line, line), "already in the list")
        self.assertContains(self.transfer(), "at least one product", html=False)
        for quantity in (0, -1, "", "1.5"):
            self.transfer({**line, "quantity": quantity})
        self.assertFalse(Transfer.objects.exists())

    def test_one_warehouse_is_not_enough(self):
        self.shop.delete()
        page = self.client.get(reverse("transfer_add"))
        self.assertContains(page, "at least two open warehouses")
        self.assertContains(page, reverse("warehouse_add"))


class AdjustmentTests(ManagerTestCase):
    def adjust(self, product, **data):
        return self.client.post(
            reverse("adjustment_add"),
            {
                "product": product.pk,
                "warehouse": self.main.pk,
                "direction": "remove",
                "quantity": 2,
                "reason": "Damaged",
                **data,
            },
            follow=True,
        )

    def test_remove_and_add(self):
        product = make_product(self.manager, stock=5)
        page = self.adjust(product, note="dropped")
        self.assertContains(page, "Laptop Dell now has 3 in Main warehouse.")
        self.adjust(product, direction="add", quantity=10, reason="Found")
        self.assertEqual(stock_of(product), 13)
        found, damaged = StockMovement.objects.filter(kind="adjustment")
        self.assertEqual((damaged.quantity, damaged.note), (-2, "Damaged: dropped"))
        self.assertEqual((found.quantity, found.balance), (10, 13))
        self.assertEqual(AuditLog.objects.filter(action="adjusted stock").count(), 2)

    def test_stock_cannot_go_below_zero(self):
        product = make_product(self.manager, stock=5)
        self.assertContains(self.adjust(product, quantity=6), "Only 5 of Laptop Dell")
        self.adjust(product, quantity=-3)
        self.assertEqual(stock_of(product), 5)


class ListTests(ManagerTestCase):
    def test_stock_per_warehouse(self):
        shop = Warehouse.objects.create(name="Shop")
        make_product(self.manager, "Laptop", 20)
        make_product(self.manager, "Mouse", 5, warehouse=shop)
        page = self.client.get(reverse("stock_list"), {"warehouse": shop.pk})
        stock = {p.name: (p.stock, p.stock_value) for p in page.context["object_list"]}
        self.assertEqual(stock["Mouse"], (5, 3000))
        self.assertEqual(stock.get("Laptop", (0, 0)), (0, 0))

    def test_movement_filters(self):
        laptop = make_product(self.manager, "Laptop", 20)
        make_product(self.manager, "Mouse", 5)
        sell(self.manager, (laptop, 1, "850"))

        def kinds(**query):
            page = self.client.get(reverse("stock_movements"), query)
            return [movement.kind for movement in page.context["object_list"]]

        self.assertEqual(kinds(), ["sale", "opening", "opening"])
        self.assertEqual(kinds(kind="sale"), ["sale"])
        self.assertEqual(kinds(q="laptop"), ["sale", "opening"])
        self.assertEqual(kinds(q="SAL-"), ["sale"])
        self.assertEqual(kinds(end="2020-01-01"), [])


class ExcelTests(ManagerTestCase):
    def upload(self, *rows, header=None, content=None):
        if content is None:
            book = Workbook()
            book.active.append(header or importing.COLUMNS)
            for row in rows:
                book.active.append(row)
            file = BytesIO()
            book.save(file)
            content = file.getvalue()
        return self.client.post(
            reverse("product_import"),
            {"file": SimpleUploadedFile("products.xlsx", content)},
            follow=True,
        )

    def test_import_adds_and_updates(self):
        old = make_product(self.manager, "Mouse", 7, sku="MOU-1", price="20", barcode="9")
        shop = Warehouse.objects.create(name="Shop")
        page = self.upload(
            # A barcode that Excel stored as a number, and a new category.
            ["Laptop", "lap-1", 6291041500213, "Electronics", "Piece", 850.5, 600, 5, 12, "shop"],
            ["Cable", "CAB-1", None, "electronics", "box", 10, None, None, None, None],
            [None] * 10,
            ["Mouse 2", "mou-1", None, None, None, 25, None, None, None, None],
        )
        self.assertContains(page, "Import finished: 2 added, 1 updated.")
        laptop = Product.objects.get(sku="LAP-1")
        self.assertEqual(laptop.barcode, "6291041500213")
        self.assertEqual((laptop.price, laptop.cost), (Decimal("850.50"), 600))
        self.assertEqual((stock_of(laptop, shop), stock_of(laptop)), (12, 12))
        self.assertEqual(Category.objects.get(), laptop.category)
        self.assertEqual(Product.objects.get(sku="CAB-1").unit.name, "Box")
        old.refresh_from_db()
        # Empty cells leave what was there, and stock is untouched.
        self.assertEqual((old.name, old.price, old.barcode), ("Mouse 2", 25, "9"))
        self.assertEqual(stock_of(old), 7)

    def test_one_mistake_stops_the_whole_file(self):
        make_product(self.manager, "Mouse", 7, sku="MOU-1", barcode="9")
        page = self.upload(
            ["Good", "GOOD", None, "New category", None, 5, None, None, None, None],
            ["", "A", None, None, None, 5, None, None, None, None],
            ["B", "B", None, None, None, -5, None, None, None, None],
            ["C", "C", "9", None, None, 5, None, None, None, None],
            ["D", "GOOD", None, None, None, 5, None, None, None, None],
            ["E", "E", None, None, "barrel", 5, None, None, None, None],
            ["F", "F", None, None, None, 5, None, None, 3, "Nowhere"],
            ["Mouse", "MOU-1", None, None, None, 5, None, None, 3, None],
        )
        for text in (
            "Row 3. Name:",
            "Row 4. Selling price:",
            "Row 5. Barcode:",
            "Row 6. SKU: GOOD is in the file twice.",
            "Row 7. Unit: barrel",
            "Row 8. Warehouse: Nowhere",
            "Row 9. Opening stock:",
        ):
            self.assertContains(page, text)
        self.assertEqual(Product.objects.count(), 1)
        self.assertFalse(Category.objects.exists())

    def test_unusable_files(self):
        self.assertContains(self.upload(content=b"not excel"), "not an Excel file")
        self.assertContains(self.upload(header=["Name"]), "SKU, Selling price")
        self.assertContains(self.upload(), "no products in it")
        with mock.patch.object(importing, "MAX_BYTES", 10):
            self.assertContains(self.upload(["A"]), "larger than 5 MB")
        with mock.patch.object(importing, "MAX_UNPACKED", 10):
            self.assertContains(self.upload(["A"]), "too large to open")
        with mock.patch.object(importing, "MAX_ROWS", 1):
            row = ["A", "A", None, None, None, 1, None, None, None, None]
            self.assertContains(self.upload(row, row), "at most 1 products")
        self.assertFalse(Product.objects.exists())

    def test_the_template_can_be_imported(self):
        template = self.client.get(reverse("product_import_template"))
        self.assertEqual(read_xlsx(template)[0], importing.COLUMNS)
        page = self.upload(content=template.content)
        self.assertContains(page, "Import finished: 1 added")
        self.assertEqual(stock_of(Product.objects.get(sku="LAP-001")), 50)

    def test_export_matches_the_filters(self):
        make_product(self.manager, "Laptop", 20)
        make_product(self.manager, "=1+1", 5, sku="X")
        response = self.client.get(reverse("products"), {"format": "xlsx"})
        rows = read_xlsx(response)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(len(rows), 3)
        # A name that looks like a formula stays text.
        self.assertIn("=1+1", [row[0] for row in rows])
        self.assertNotIn(b"<f>", response.content)
        rows = read_xlsx(
            self.client.get(reverse("products"), {"format": "xlsx", "q": "laptop"})
        )
        record = dict(zip(rows[0], rows[1], strict=True))
        self.assertEqual((record["SKU"], record["Stock"]), ("LAPTOP", 20))
        self.assertEqual((record["Price"], record["Unit"]), (850, "pcs"))
        for name in ("stock_list", "stock_movements"):
            self.assertGreater(
                len(read_xlsx(self.client.get(reverse(name), {"format": "xlsx"}))), 2
            )
