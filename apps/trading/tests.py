from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.roles import Role
from apps.accounts.tests.utils import make_admin, make_user
from apps.audit.models import AuditLog
from apps.company.models import Company
from apps.core.testing import (
    levels,
    line_data,
    main_warehouse,
    make_product,
    order,
    read_xlsx,
    sell,
    stock_of,
)
from apps.inventory.models import Product, StockMovement, Warehouse

from . import pdf, services
from .models import (
    Customer,
    Purchase,
    PurchaseReturn,
    Sale,
    SaleLine,
    SaleReturn,
    Supplier,
)


class TradingTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()
        cls.manager = make_user("m@example.com", role=Role.MANAGER)
        cls.staff = make_user("s@example.com", full_name="Sara Staff")
        cls.main = main_warehouse()
        cls.laptop = make_product(cls.admin, stock=10, barcode="629")
        cls.mouse = make_product(cls.admin, "Mouse", 30, price="25", cost="17.5")

    def setUp(self):
        self.client.force_login(self.admin)

    def quantities(self, url, document, *amounts, **data):
        lines = zip(document.lines.all(), amounts, strict=True)
        return self.client.post(
            url, {f"line_{line.pk}": n for line, n in lines} | data, follow=True
        )


class ContactTests(TradingTestCase):
    def test_add_edit_and_delete(self):
        for kind, model in (("supplier", Supplier), ("customer", Customer)):
            with self.subTest(kind):
                data = {"name": "Amal Trading", "phone": "+252 63", "email": "a@b.co"}
                self.client.post(reverse(f"{kind}_add"), data)
                contact = model.objects.get()
                self.client.post(
                    reverse(f"{kind}_edit", args=[contact.pk]), {**data, "name": "Hodan"}
                )
                page = self.client.get(reverse(f"{kind}_list"), {"q": "hod"})
                self.assertContains(page, "+252 63")
                self.client.post(reverse(f"{kind}_delete", args=[contact.pk]))
                self.assertFalse(model.objects.exists())
                self.client.post(reverse(f"{kind}_add"), {"name": "X", "email": "no"})
                self.assertFalse(model.objects.exists())

    def test_contacts_with_documents_cannot_be_deleted(self):
        customer = Customer.objects.create(name="Amal")
        sell(self.admin, (self.laptop, 1, "850"), customer=customer)
        supplier = order(self.admin, (self.laptop, 1, "600")).supplier
        for kind, contact in (("supplier", supplier), ("customer", customer)):
            page = self.client.post(
                reverse(f"{kind}_delete", args=[contact.pk]), follow=True
            )
            self.assertContains(page, "is used by other records")


class PurchaseTests(TradingTestCase):
    def add(self, *lines, **data):
        supplier, _ = Supplier.objects.get_or_create(name="Dell")
        return self.client.post(
            reverse("purchase_add"),
            {
                "supplier": supplier.pk,
                "warehouse": self.main.pk,
                "reference": "INV-7",
                **line_data(*lines),
                **data,
            },
            follow=True,
        )

    def test_an_order_waits_until_the_goods_arrive(self):
        page = self.add(
            {"product": self.laptop, "quantity": 10, "unit_cost": "700"},
            {"product": self.mouse, "quantity": 5, "unit_cost": "17.50"},
        )
        purchase = Purchase.objects.with_totals().get()
        self.assertContains(page, purchase.number)
        self.assertEqual((purchase.status, purchase.ordered), ("ordered", Decimal("7087.5")))
        self.assertEqual((purchase.value, stock_of(self.laptop)), (0, 10))

        url = reverse("purchase_receive", args=[purchase.pk])
        self.quantities(url, purchase, 4, 0)
        purchase = Purchase.objects.with_totals().get()
        self.assertEqual((purchase.status, purchase.value), ("partial", 2800))
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (14, 30))
        self.laptop.refresh_from_db()
        # (10 x 600 + 4 x 700) / 14
        self.assertEqual(self.laptop.cost, Decimal("628.5714"))

        self.quantities(url, purchase, 7, 5)
        self.assertEqual(stock_of(self.laptop), 14)
        self.quantities(url, purchase, 6, 5)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "received")
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (20, 35))
        # Sending the same form again adds nothing.
        self.quantities(url, purchase, 6, 5)
        self.assertEqual(stock_of(self.laptop), 20)
        self.assertEqual(self.client.get(url).status_code, 404)
        movements = StockMovement.objects.filter(reference=purchase.number)
        self.assertEqual(movements.count(), 3)

    def test_goods_can_be_received_at_once(self):
        self.add({"product": self.laptop, "quantity": 5, "unit_cost": 600}, receive_now="on")
        self.assertEqual(Purchase.objects.get().status, "received")
        self.assertEqual(stock_of(self.laptop), 15)

    def test_mistakes_are_refused(self):
        line = {"product": self.laptop, "quantity": 1, "unit_cost": 600}
        self.add(line, supplier="")
        self.add({**line, "unit_cost": -1})
        self.add({**line, "unit_cost": ""})
        self.add({**line, "quantity": 0})
        self.add({**line, "product": 999999})
        self.add()
        self.assertFalse(Purchase.objects.exists())

    def test_cancel_and_close(self):
        first = order(self.admin, (self.laptop, 5, "600"))
        second = order(self.admin, (self.laptop, 5, "600"))
        services.receive_purchase(second, {second.lines.get().pk: 2}, user=self.admin)
        for purchase, status in ((first, "cancelled"), (second, "closed")):
            url = reverse("purchase_close", args=[purchase.pk])
            self.client.post(url)
            purchase.refresh_from_db()
            self.assertEqual(purchase.status, status)
            self.assertContains(self.client.post(url, follow=True), purchase.number)
            with self.assertRaises(services.NotAllowed):
                services.receive_purchase(
                    purchase, {purchase.lines.get().pk: 1}, user=self.admin
                )
        self.assertEqual(stock_of(self.laptop), 12)

    def test_return_to_supplier(self):
        purchase = order(self.admin, (self.laptop, 5, "600"), receive=True)
        url = reverse("purchase_return", args=[purchase.pk])
        self.assertContains(self.quantities(url, purchase, 2), "This field is required")
        self.quantities(url, purchase, 6, reason="Faulty")
        self.assertEqual(stock_of(self.laptop), 15)
        page = self.quantities(url, purchase, 2, reason="Faulty")
        self.assertContains(page, "stock is up to date")
        self.assertEqual(stock_of(self.laptop), 13)
        self.assertEqual(Purchase.objects.with_totals().get().value, 1800)
        self.quantities(url, purchase, 4, reason="Faulty")
        self.assertEqual((stock_of(self.laptop), PurchaseReturn.objects.count()), (13, 1))

    def test_goods_already_sold_cannot_be_returned(self):
        purchase = order(self.admin, (self.laptop, 5, "600"), receive=True)
        sell(self.admin, (self.laptop, 14, "850"))
        url = reverse("purchase_return", args=[purchase.pk])
        page = self.quantities(url, purchase, 5, reason="Faulty")
        self.assertContains(page, "Only 1 of Laptop Dell")
        self.assertFalse(PurchaseReturn.objects.exists())
        self.assertEqual(purchase.lines.get().returned, 0)

    def test_filters(self):
        order(self.admin, (self.laptop, 5, "600"))
        order(self.admin, (self.laptop, 5, "600"), receive=True, reference="ABC")

        def statuses(**query):
            page = self.client.get(reverse("purchase_list"), query)
            return [purchase.status for purchase in page.context["object_list"]]

        self.assertEqual(statuses(), ["received", "ordered"])
        self.assertEqual(statuses(status="awaiting"), ["ordered"])
        self.assertEqual(statuses(q="abc"), ["received"])
        self.assertEqual(statuses(q="dell", status="received"), ["received"])


class SaleTests(TradingTestCase):
    def add(self, *lines, **data):
        return self.client.post(
            reverse("sale_add"),
            {
                "warehouse": self.main.pk,
                "payment_method": "cash",
                "paid": "on",
                **line_data(*lines),
                **data,
            },
            follow=True,
        )

    def test_a_sale_takes_stock_and_keeps_its_cost(self):
        customer = Customer.objects.create(name="Amal")
        page = self.add(
            {"product": self.laptop, "quantity": 2, "unit_price": "850"},
            {"product": self.mouse, "quantity": 3, "unit_price": "24.99"},
            customer=customer.pk,
        )
        sale = Sale.objects.with_totals().get()
        self.assertContains(page, sale.number)
        self.assertEqual(sale.revenue, Decimal("1774.97"))
        self.assertEqual(sale.cost, Decimal("1252.5"))
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (8, 27))
        self.assertEqual((sale.customer, sale.created_by), (customer, self.admin))
        # Later changes leave the recorded sale alone.
        Product.objects.update(price=1, cost=1)
        order(self.admin, (self.laptop, 5, "1"), receive=True)
        again = Sale.objects.with_totals().get()
        self.assertEqual((again.revenue, again.cost), (sale.revenue, sale.cost))

    def test_too_much_changes_nothing(self):
        page = self.add(
            {"product": self.mouse, "quantity": 1, "unit_price": 25},
            {"product": self.laptop, "quantity": 11, "unit_price": 850},
        )
        self.assertContains(page, "Only 10 in Main warehouse.")
        self.assertFalse(Sale.objects.exists())
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (10, 30))
        # What was typed is still there.
        self.assertContains(page, 'value="11"')

    def test_stock_in_another_warehouse_does_not_count(self):
        shop = Warehouse.objects.create(name="Shop")
        page = self.add(
            {"product": self.laptop, "quantity": 1, "unit_price": 850}, warehouse=shop.pk
        )
        self.assertContains(page, "Only 0 in Shop.")
        self.assertFalse(Sale.objects.exists())

    def test_mistakes_are_refused(self):
        line = {"product": self.laptop, "quantity": 1, "unit_price": 850}
        for wrong in (
            {"quantity": 0},
            {"quantity": -5},
            {"quantity": "1.5"},
            {"quantity": "two"},
            {"unit_price": -1},
            {"unit_price": ""},
            {"unit_price": "1e9999"},
            {"product": ""},
        ):
            with self.subTest(wrong):
                self.assertEqual(self.add({**line, **wrong}).status_code, 200)
        self.add(line, line)
        self.add(line, payment_method="cheque")
        self.add()
        Product.objects.filter(pk=self.laptop.pk).update(is_active=False)
        self.add(line)
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(stock_of(self.laptop), 10)

    def test_removed_lines_are_not_sold(self):
        self.add(
            {"product": self.laptop, "quantity": 1, "unit_price": 850},
            {"product": self.mouse, "quantity": 1, "unit_price": 25, "DELETE": "on"},
        )
        self.assertEqual(SaleLine.objects.get().product, self.laptop)

    def test_the_page_knows_codes_prices_and_stock(self):
        page = self.client.get(reverse("sale_add"), {"product": self.laptop.pk})
        data = page.context["product_data"][self.laptop.pk]
        self.assertEqual(data["codes"], ["LAPTOP-DELL", "629"])
        self.assertEqual((data["amount"], data["stock"]), ("850.00", {self.main.pk: 10}))
        self.assertContains(page, f'<option value="{self.laptop.pk}" selected>')
        # Costs are not for sales staff, so they aren't in the page either.
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(reverse("sale_add")), "600.00")

    def test_payment_later(self):
        self.add({"product": self.laptop, "quantity": 1, "unit_price": 850}, paid="")
        sale = Sale.objects.get()
        self.assertEqual(sale.payment_status, "Not paid")
        receipt = reverse("sale_receipt", args=[sale.pk])
        self.assertEqual(self.client.get(receipt).status_code, 404)
        url = reverse("sale_pay", args=[sale.pk])
        self.client.post(url, {"payment_method": "nonsense"})
        self.assertIsNone(Sale.objects.get().paid_at)
        self.client.post(url, {"payment_method": "mobile"})
        sale.refresh_from_db()
        paid_at = sale.paid_at
        self.assertEqual(sale.payment_method, "mobile")
        page = self.client.post(url, {"payment_method": "cash"}, follow=True)
        self.assertContains(page, "already paid")
        sale.refresh_from_db()
        self.assertEqual((sale.payment_method, sale.paid_at), ("mobile", paid_at))
        self.assertEqual(self.client.get(receipt).status_code, 200)

    def test_staff_only_reach_their_own_sales(self):
        own = sell(self.staff, (self.laptop, 1, "850"))
        other = sell(self.admin, (self.laptop, 1, "777"), paid=False)
        self.client.force_login(self.staff)
        page = self.client.get(reverse("sale_list"))
        self.assertEqual(list(page.context["object_list"]), [own])
        self.assertEqual(self.client.get(own.get_absolute_url()).status_code, 200)
        for name in ("sale_detail", "sale_invoice", "sale_receipt"):
            self.assertEqual(
                self.client.get(reverse(name, args=[other.pk])).status_code, 404
            )
        pay = reverse("sale_pay", args=[other.pk])
        self.assertEqual(self.client.post(pay, {"payment_method": "cash"}).status_code, 404)
        rows = read_xlsx(self.client.get(reverse("sale_list"), {"format": "xlsx"}))
        # The heading, one sale and the total.
        self.assertEqual(len(rows), 3)

    def test_filters(self):
        customer = Customer.objects.create(name="Amal")
        first = sell(self.admin, (self.laptop, 1, "850"), customer=customer, days_ago=9)
        second = sell(self.admin, (self.laptop, 1, "850"), paid=False)

        def found(**query):
            return list(self.client.get(reverse("sale_list"), query).context["object_list"])

        self.assertEqual(found(), [second, first])
        self.assertEqual(found(payment="unpaid"), [second])
        self.assertEqual(found(customer=customer.pk), [first])
        self.assertEqual(found(q="amal"), [first])
        self.assertEqual(found(q=second.number.lower()), [second])
        self.assertEqual(found(start=str(second.created_at.date())), [second])
        self.assertEqual(found(start="nonsense"), [second, first])


class CustomerReturnTests(TradingTestCase):
    def setUp(self):
        super().setUp()
        self.sale = sell(self.staff, (self.laptop, 4, "850"), (self.mouse, 2, "25"))
        self.url = reverse("sale_return", args=[self.sale.pk])

    def test_goods_come_back_at_their_old_cost(self):
        order(self.admin, (self.laptop, 6, "900"), receive=True)
        # Now 6 at 600 and 6 at 900, so 750 on average. Three more come back at 600.
        page = self.quantities(self.url, self.sale, 3, 0, reason="Wrong size")
        self.assertContains(page, "The value of the goods is $2,550.")
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (15, 28))
        self.laptop.refresh_from_db()
        self.assertEqual(self.laptop.cost, Decimal("720"))
        sale = Sale.objects.with_totals().get()
        self.assertEqual((sale.billed, sale.revenue, sale.cost), (3450, 900, 635))
        self.assertTrue(AuditLog.objects.filter(action="returned by customer").exists())

    def test_never_more_than_was_sold(self):
        self.quantities(self.url, self.sale, 3, 0, reason="Wrong size")
        for amount in (2, -1):
            self.quantities(self.url, self.sale, amount, 0, reason="Wrong size")
        self.quantities(self.url, self.sale, 0, 0, reason="Wrong size")
        self.assertEqual((stock_of(self.laptop), SaleReturn.objects.count()), (9, 1))
        self.quantities(self.url, self.sale, 1, 2, reason="Wrong size")
        self.assertEqual((stock_of(self.laptop), stock_of(self.mouse)), (10, 30))
        page = self.client.get(self.url, follow=True)
        self.assertContains(page, "nothing left to process")

    def test_unknown_cost_does_not_lower_the_average(self):
        free = make_product(self.admin, "Free", 5, cost="0")
        sale = sell(self.admin, (free, 1, "10"))
        order(self.admin, (free, 5, "8"), receive=True)
        services.return_sale(
            sale, {sale.lines.get().pk: 1}, user=self.admin, reason="Unused"
        )
        free.refresh_from_db()
        self.assertEqual(free.cost, 8)

    def test_only_administrators_take_goods_back(self):
        for user in (self.staff, self.manager):
            self.client.force_login(user)
            page = self.quantities(self.url, self.sale, 1, 0, reason="x")
            self.assertEqual(page.status_code, 403)
        self.assertFalse(SaleReturn.objects.exists())

    def test_a_return_starts_from_the_number(self):
        purchase = order(self.admin, (self.laptop, 1, "600"), receive=True)
        url = reverse("return_add")

        def start(number):
            return self.client.post(url, {"number": number})

        self.assertRedirects(start(self.sale.number.lower()), self.url)
        self.assertRedirects(
            start(purchase.number), reverse("purchase_return", args=[purchase.pk])
        )
        self.assertEqual(start("SAL-99999").status_code, 200)
        self.assertEqual(start("nonsense").status_code, 200)
        # A manager can return purchases only.
        self.client.force_login(self.manager)
        self.assertEqual(start(self.sale.number).status_code, 200)

    def test_lists(self):
        self.quantities(self.url, self.sale, 1, 1, reason="Wrong size")
        page = self.client.get(reverse("return_list"))
        (row,) = page.context["object_list"]
        self.assertEqual((row.units, row.value), (2, 875))
        rows = read_xlsx(self.client.get(reverse("return_list"), {"format": "xlsx"}))
        self.assertEqual(len(rows), 2)


class PdfTests(TradingTestCase):
    def test_invoice_and_receipt(self):
        Company(name="Baar Ubax", currency_symbol="$").save()
        customer = Customer.objects.create(name="Amal & <b>Sons</b>", address="Road 1")
        sale = sell(self.staff, (self.laptop, 1, "850"), customer=customer)
        for name in ("invoice", "receipt"):
            response = self.client.get(reverse(f"sale_{name}", args=[sale.pk]))
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertIn(f"{name}-{sale.number}.pdf", response["Content-Disposition"])
            self.assertTrue(response.content.startswith(b"%PDF"))

    def test_many_lines_and_long_names(self):
        products = [
            make_product(self.admin, f"Product {n} " + "long name " * 12, 5, sku=f"P{n}")
            for n in range(60)
        ]
        sale = sell(self.admin, *[(product, 1, "1") for product in products])
        sale = Sale.objects.with_totals().get(pk=sale.pk)
        self.assertGreater(pdf.invoice(sale).count(b"/Type /Page\n"), 1)
        self.assertTrue(pdf.receipt(sale).startswith(b"%PDF"))


class WholeStoryTests(TradingTestCase):
    def test_stock_adds_up_after_everything(self):
        shop = Warehouse.objects.create(name="Shop")
        purchase = order(self.admin, (self.laptop, 20, "650"), receive=True)
        self.client.post(
            reverse("transfer_add"),
            {
                "source": self.main.pk,
                "destination": shop.pk,
                **line_data({"product": self.laptop, "quantity": 12}),
            },
        )
        sale = sell(self.staff, (self.laptop, 5, "850"), warehouse=shop)
        services.return_sale(
            sale, {sale.lines.get().pk: 2}, user=self.admin, reason="Faulty"
        )
        services.return_purchase(
            purchase, {purchase.lines.get().pk: 3}, user=self.admin, reason="Faulty"
        )
        self.assertEqual(
            levels(),
            {
                ("Laptop Dell", "Main warehouse"): 10 + 20 - 12 - 3,
                ("Laptop Dell", "Shop"): 12 - 5 + 2,
                ("Mouse", "Main warehouse"): 30,
            },
        )
        for (name, place), quantity in levels().items():
            movements = StockMovement.objects.filter(
                product__name=name, warehouse__name=place
            )
            self.assertEqual(sum(m.quantity for m in movements), quantity)
