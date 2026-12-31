"""Tests that need real transactions, or a database in an older shape."""

import threading

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.accounts.tests.utils import make_admin, make_user
from apps.core.testing import levels, main_warehouse, make_product, order, sell, stock_of
from apps.trading.models import Purchase, Sale

from .models import Category, Product, StockMovement
from .stock import NotEnoughStock


class SimultaneousTests(TransactionTestCase):
    """Real transactions on separate connections, as with several cashiers."""

    def run_together(self, *jobs):
        outcomes = []
        ready = threading.Barrier(len(jobs))

        def run(job):
            ready.wait()
            try:
                job()
                outcomes.append("done")
            except NotEnoughStock:
                outcomes.append("refused")
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=[job]) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        return sorted(outcomes)

    def test_the_last_item_is_sold_once(self):
        user = make_user()
        product = make_product(user, stock=1)
        main_warehouse()
        outcomes = self.run_together(*[lambda: sell(user, (product, 1, "850"))] * 4)
        self.assertEqual(outcomes, ["done"] + ["refused"] * 3)
        self.assertEqual(stock_of(product), 0)
        self.assertEqual(StockMovement.objects.filter(kind="sale").count(), 1)

    def test_products_in_opposite_order_do_not_block_each_other(self):
        user = make_user()
        a, b = make_product(user, "A", 100), make_product(user, "B", 100)
        lines = [(a, 1, "1"), (b, 1, "1")]
        outcomes = self.run_together(
            *[lambda: sell(user, *lines), lambda: sell(user, *reversed(lines))] * 3
        )
        self.assertEqual(outcomes, ["done"] * 6)
        self.assertEqual((stock_of(a), stock_of(b)), (94, 94))


class UpgradeTests(TransactionTestCase):
    """Data from the first version survives the move to the new structure."""

    before = [("inventory", "0001_initial"), ("trading", None)]

    def migrate(self, targets):
        MigrationExecutor(connection).migrate(targets)
        reached = [target for target in targets if target[1]]
        return MigrationExecutor(connection).loader.project_state(reached).apps

    def setUp(self):
        latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(self.migrate, latest)

    def test_products_sales_and_purchases_are_carried_over(self):
        user = make_admin()
        old = self.migrate(self.before)
        OldProduct = old.get_model("inventory", "Product")
        OldMovement = old.get_model("inventory", "StockMovement")
        laptop = OldProduct.objects.create(
            name="Laptop", sku="LAP", category="Electronics", price=850
        )
        OldProduct.objects.create(name="Mouse", sku="MOU", category="electronics", price=20)
        OldProduct.objects.create(name="Desk", sku="DES", price=90)
        for kind, quantity, price in (
            ("opening", 10, None),
            ("purchase", 10, 700),
            ("sale", -4, 850),
            ("adjustment", -1, None),
        ):
            OldMovement.objects.create(
                product=laptop,
                kind=kind,
                quantity=quantity,
                unit_price=price,
                created_by_id=user.pk,
            )

        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

        laptop = Product.objects.with_stock().get(sku="LAP")
        self.assertEqual((laptop.stock, laptop.cost), (15, 700))
        self.assertEqual(levels(), {("Laptop", "Main warehouse"): 15})
        self.assertEqual(Category.objects.get().products.count(), 2)
        self.assertIsNone(Product.objects.get(sku="DES").category)
        self.assertEqual(
            list(StockMovement.objects.order_by("pk").values_list("balance", flat=True)),
            [10, 20, 16, 15],
        )
        sale = Sale.objects.with_totals().get()
        self.assertEqual((sale.revenue, sale.cost), (3400, 2800))
        self.assertEqual((sale.created_by, sale.payment_status), (user, "Paid"))
        purchase = Purchase.objects.with_totals().get()
        self.assertEqual((purchase.value, purchase.status), (7000, "received"))
        # The upgraded data works with the new code.
        sell(user, (laptop, 1, "850"))
        order(user, (laptop, 5, "700"), receive=True)
        self.assertEqual(stock_of(laptop), 19)
