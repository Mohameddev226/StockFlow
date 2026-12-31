import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Everything has a value now, so the new columns become required."""

    dependencies = [
        ("inventory", "0003_fill_warehouses"),
        # Old sales and purchases have to be copied before their price goes.
        ("trading", "0002_from_movements"),
    ]

    operations = [
        migrations.RemoveField("product", "category_name"),
        migrations.RemoveConstraint("product", "product_price_not_negative"),
        migrations.RemoveConstraint("stockmovement", "movement_quantity_matches_kind"),
        migrations.RemoveConstraint("stockmovement", "movement_unit_price_not_negative"),
        migrations.RemoveField("stockmovement", "unit_price"),
        migrations.AlterField(
            "product",
            "unit",
            models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="products", to="inventory.unit"),
        ),
        migrations.AlterField("stockmovement", "balance", models.IntegerField()),
        migrations.AlterField("stockmovement", "quantity", models.IntegerField()),
        migrations.AlterField(
            "stockmovement",
            "unit_cost",
            models.DecimalField(decimal_places=4, max_digits=14),
        ),
        migrations.AlterField(
            "stockmovement",
            "warehouse",
            models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="inventory.warehouse"),
        ),
        migrations.AlterField(
            "stockmovement",
            "kind",
            models.CharField(
                choices=[
                    ("opening", "Opening stock"),
                    ("purchase", "Purchase"),
                    ("sale", "Sale"),
                    ("sale_return", "Customer return"),
                    ("purchase_return", "Supplier return"),
                    ("transfer", "Transfer"),
                    ("adjustment", "Adjustment"),
                ],
                max_length=20,
            ),
        ),
        migrations.AddConstraint(
            "product",
            models.CheckConstraint(condition=models.Q(("price__gte", 0), ("cost__gte", 0)), name="product_price_not_negative"),
        ),
        migrations.AddConstraint(
            "product",
            models.UniqueConstraint(
                condition=models.Q(("barcode", ""), _negated=True),
                fields=("barcode",),
                name="product_barcode_unique",
                violation_error_message="Another product already uses this barcode.",
            ),
        ),
        migrations.AddConstraint(
            "stockmovement",
            models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kind__in", ["sale", "purchase_return"]), ("quantity__lt", 0)),
                    models.Q(("kind__in", ["opening", "purchase", "sale_return"]), ("quantity__gt", 0)),
                    models.Q(("kind__in", ["transfer", "adjustment"]), models.Q(("quantity", 0), _negated=True)),
                    _connector="OR",
                ),
                name="movement_quantity_matches_kind",
            ),
        ),
        migrations.AddConstraint(
            "stockmovement",
            models.CheckConstraint(
                condition=models.Q(("balance__gte", 0), ("unit_cost__gte", 0)),
                name="movement_values_not_negative",
            ),
        ),
    ]
