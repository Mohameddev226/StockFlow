import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.core.numbers


def unique_name(model):
    return models.UniqueConstraint(
        django.db.models.functions.text.Lower("name"),
        name=f"{model}_name_unique",
        violation_error_message="That name is already in use.",
    )


class Migration(migrations.Migration):
    """New tables, and new columns that stay empty until the next migration."""

    dependencies = [
        ("inventory", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80)),
                ("description", models.CharField(blank=True, max_length=250)),
            ],
            options={
                "verbose_name_plural": "categories",
                "ordering": ["name"],
                "constraints": [unique_name("category")],
            },
        ),
        migrations.CreateModel(
            name="Unit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(help_text="For example Piece or Box.", max_length=40)),
                ("abbreviation", models.CharField(help_text="Shown after quantities, for example pcs or box.", max_length=10)),
            ],
            options={"ordering": ["name"], "constraints": [unique_name("unit")]},
        ),
        migrations.CreateModel(
            name="Warehouse",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80)),
                ("address", models.CharField(blank=True, max_length=250)),
                ("is_active", models.BooleanField(default=True, help_text="A closed warehouse can't receive, sell or transfer stock.", verbose_name="open")),
            ],
            options={"ordering": ["name"], "constraints": [unique_name("warehouse")]},
        ),
        migrations.CreateModel(
            name="StockLevel",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.IntegerField(default=0)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="levels", to="inventory.product")),
                ("warehouse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="levels", to="inventory.warehouse")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("product", "warehouse"), name="stock_level_unique"),
                    models.CheckConstraint(condition=models.Q(("quantity__gte", 0)), name="stock_level_not_negative"),
                ],
            },
        ),
        migrations.CreateModel(
            name="Transfer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("note", models.CharField(blank=True, max_length=200)),
                ("created_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("destination", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="transfers_in", to="inventory.warehouse")),
                ("source", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="transfers_out", to="inventory.warehouse")),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("source", models.F("destination")), _negated=True), name="transfer_between_two")
                ],
            },
            bases=(apps.core.numbers.Numbered, models.Model),
        ),
        migrations.CreateModel(
            name="TransferLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="inventory.product")),
                ("transfer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="lines", to="inventory.transfer")),
            ],
            options={
                "ordering": ["pk"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("quantity__gt", 0)), name="transfer_line_quantity_positive")
                ],
            },
        ),
        # The old text category becomes a link to the new table.
        migrations.RenameField("product", "category", "category_name"),
        migrations.AddField(
            "product",
            "category",
            models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="inventory.category"),
        ),
        migrations.AddField(
            "product",
            "unit",
            models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="products", to="inventory.unit"),
        ),
        migrations.AddField(
            "product",
            "barcode",
            models.CharField(blank=True, default="", help_text="The number under the barcode. Leave empty if there is none.", max_length=64),
            preserve_default=False,
        ),
        migrations.AddField(
            "product",
            "cost",
            models.DecimalField(decimal_places=4, default=0, help_text="What one unit costs you. Receiving a purchase updates the average.", max_digits=14, validators=[django.core.validators.MinValueValidator(0)], verbose_name="cost price"),
        ),
        migrations.AddField(
            "product",
            "is_active",
            models.BooleanField(default=True, help_text="Inactive products keep their history but can't be bought or sold.", verbose_name="active"),
        ),
        migrations.AddField(
            "stockmovement",
            "warehouse",
            models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="inventory.warehouse"),
        ),
        migrations.AddField("stockmovement", "balance", models.IntegerField(null=True)),
        migrations.AddField(
            "stockmovement",
            "unit_cost",
            models.DecimalField(decimal_places=4, max_digits=14, null=True),
        ),
        migrations.AddField(
            "stockmovement",
            "reference",
            models.CharField(blank=True, db_index=True, default="", max_length=20),
            preserve_default=False,
        ),
    ]
