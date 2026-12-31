"""Move existing products and movements into the new structure.

Nothing is thrown away: text categories become categories, and all stock so far
goes into a first warehouse called "Main warehouse".
"""

from collections import defaultdict
from decimal import Decimal

from django.db import migrations

UNITS = [("Piece", "pcs"), ("Box", "box"), ("Pack", "pack"), ("Set", "set")]


def fill(apps, schema_editor):
    Category = apps.get_model("inventory", "Category")
    Unit = apps.get_model("inventory", "Unit")
    Warehouse = apps.get_model("inventory", "Warehouse")
    Product = apps.get_model("inventory", "Product")
    StockLevel = apps.get_model("inventory", "StockLevel")
    StockMovement = apps.get_model("inventory", "StockMovement")

    units = [Unit.objects.create(name=n, abbreviation=a) for n, a in UNITS]
    warehouse = Warehouse.objects.create(name="Main warehouse")

    categories = {}
    for product in Product.objects.order_by("pk"):
        name = product.category_name.strip()
        if name and name.lower() not in categories:
            categories[name.lower()] = Category.objects.create(name=name)
        product.category = categories.get(name.lower())
        product.unit = units[0]
        product.save()

    # Replay the history to get each product's average cost and balances.
    stock = defaultdict(int)
    cost = defaultdict(Decimal)
    # Opening stock had no cost, so it counts at the first price ever paid.
    purchases = StockMovement.objects.filter(kind="purchase", unit_price__isnull=False)
    for movement in purchases.order_by("-created_at", "-pk"):
        cost[movement.product_id] = movement.unit_price
    for movement in StockMovement.objects.order_by("created_at", "pk").iterator():
        key = movement.product_id
        if movement.kind == "purchase" and movement.unit_price is not None:
            before = max(stock[key], 0)
            total = before * cost[key] + movement.quantity * movement.unit_price
            cost[key] = round(total / (before + movement.quantity), 4)
            movement.unit_cost = movement.unit_price
        else:
            movement.unit_cost = cost[key]
        stock[key] += movement.quantity
        movement.balance = max(stock[key], 0)
        movement.warehouse = warehouse
        movement.save()
    for key, quantity in stock.items():
        StockLevel.objects.create(
            product_id=key, warehouse=warehouse, quantity=quantity
        )
        Product.objects.filter(pk=key).update(cost=cost[key])


def restore(apps, schema_editor):
    Product = apps.get_model("inventory", "Product")
    for product in Product.objects.filter(category__isnull=False).select_related("category"):
        Product.objects.filter(pk=product.pk).update(category_name=product.category.name)
    apps.get_model("inventory", "StockMovement").objects.update(warehouse=None)
    Product.objects.update(category=None, unit=None)
    for name in ("StockLevel", "Category", "Unit", "Warehouse"):
        apps.get_model("inventory", name).objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("inventory", "0002_warehouses")]
    operations = [migrations.RunPython(fill, restore)]
