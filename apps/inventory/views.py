from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, FormView, View

from apps.audit.models import record
from apps.core.excel import workbook_response
from apps.core.forms import in_period
from apps.core.links import reference_url
from apps.core.tables import Actions, Column, Table
from apps.core.views import AddPage, DeletePage, EditPage, ListPage

from .forms import (
    INACTIVE,
    AdjustmentForm,
    CategoryForm,
    ImportForm,
    MovementFilterForm,
    NewProductForm,
    ProductFilterForm,
    ProductForm,
    StockFilterForm,
    TransferForm,
    TransferLines,
    UnitForm,
    WarehouseForm,
)
from .importing import COLUMNS, EXAMPLE, ImportProblem, import_products
from .lines import DocumentPage
from .models import (
    MONEY,
    Category,
    Product,
    StockMovement,
    StockStatus,
    Transfer,
    Unit,
    Warehouse,
)
from .stock import Entry, Kind, StockError, post, transfer

INVENTORY_TABS = [
    ("Stock levels", "stock_list"),
    ("Movements", "stock_movements"),
    ("Transfers", "transfer_list"),
]


def edit_link(url_name):
    return lambda row: reverse(url_name, args=[row.pk])


def status_column():
    return Column(
        "Status",
        "stock_status_label",
        "tag",
        colour=lambda product: StockStatus(product.stock_status).colour,
    )


# Products


class StockTabsMixin:
    """Tabs with a count for each stock status."""

    def get_tabs(self):
        counts = self.matches.active().stock_counts(self.values.get("warehouse"))
        current = self.values.get("stock", "")
        query = self.request.GET.copy()
        query.pop("page", None)
        tabs = []
        choices = [("", "All"), *StockStatus.choices]
        if inactive := self.matches.filter(is_active=False).count():
            choices.append((INACTIVE, "Inactive"))
            counts[INACTIVE] = inactive
        for value, label in choices:
            query["stock"] = value
            tabs.append(
                (label, f"?{query.urlencode()}", counts[value or "total"], value == current)
            )
        return tabs

    def apply_filters(self, rows, values):
        if category := values.get("category"):
            rows = rows.filter(category=category)
        if text := values.get("q"):
            rows = rows.search(text)
        self.matches = rows
        status = values.get("stock")
        rows = rows.filter(is_active=status != INACTIVE)
        rows = rows.with_stock(values.get("warehouse")).with_value()
        rows = rows.select_related("category", "unit")
        if status in StockStatus.values:
            rows = rows.filter(stock_status=status)
        return rows

    def search(self, rows, text):
        return rows  # apply_filters() searched already, before counting


class ProductListPage(StockTabsMixin, ListPage):
    permission_required = ("accounts.view_products", "accounts.check_stock")
    model = Product
    title = "Products"
    intro = "Prices and stock for everything you sell."
    empty = "No products yet. An administrator or inventory manager can add them."
    context_object_name = "products"
    filter_form = ProductFilterForm
    search_help = "Name, SKU, barcode or category"
    export = True

    def get_buttons(self):
        if not self.request.user.has_perm("accounts.manage_products"):
            return []
        return [
            ("Add product", reverse("product_add"), "plus"),
            ("Import", reverse("product_import"), "upload"),
        ]

    def get_columns(self):
        user = self.request.user
        links = []
        if user.has_perm("accounts.record_sales"):
            links.append(
                lambda product: product.is_active
                and product.stock > 0
                and ("Sell", f"{reverse('sale_add')}?product={product.pk}")
            )
        if user.has_perm("accounts.manage_products"):
            links.append(lambda p: ("Edit", reverse("product_edit", args=[p.pk])))
        return [
            Column(
                "Product",
                "name",
                link=Product.get_absolute_url,
                sub="sku",
                sub_label="SKU",
            ),
            Column("Barcode", "barcode"),
            Column("Category", lambda p: p.category.name if p.category else ""),
            Column("Stock", "stock", "number", sub="unit.abbreviation", sub_label="Unit"),
            user.has_perm("accounts.monitor_inventory") and Column("Cost", "cost", "money"),
            Column("Price", "price", "money"),
            Column(
                "Status",
                lambda p: p.stock_status_label if p.is_active else "Inactive",
                "tag",
                colour=lambda p: StockStatus(p.stock_status).colour
                if p.is_active
                else "grey",
            ),
            links and Actions(*links),
        ]


class ProductDetailPage(PermissionRequiredMixin, DetailView):
    permission_required = ("accounts.view_products", "accounts.check_stock")
    template_name = "inventory/product_detail.html"

    def get_queryset(self):
        return (
            Product.objects.with_stock().with_value().select_related("category", "unit")
        )

    def get_context_data(self, **kwargs):
        user = self.request.user
        context = {
            "levels": Table(
                [Column("Warehouse", "warehouse.name"), Column("Stock", "quantity", "number")],
                self.object.levels.filter(quantity__gt=0)
                .select_related("warehouse")
                .order_by("warehouse__name"),
            )
        }
        if user.has_perm("accounts.monitor_inventory"):
            context["movements"] = Table(
                movement_columns(user, with_product=False),
                self.object.movements.select_related("warehouse", "created_by")[:10],
            )
        return super().get_context_data(**context, **kwargs)


class ProductMixin:
    permission_required = "accounts.manage_products"
    model = Product
    noun = "product"
    list_url = "products"


class ProductAddPage(ProductMixin, AddPage):
    form_class = NewProductForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class ProductEditPage(ProductMixin, EditPage):
    form_class = ProductForm
    delete_url = "product_delete"


class ProductDeletePage(ProductMixin, DeletePage):
    pass


class ProductImportPage(PermissionRequiredMixin, FormView):
    permission_required = "accounts.manage_products"
    template_name = "inventory/product_import.html"
    form_class = ImportForm
    success_url = reverse_lazy("products")
    extra_context = {"columns": COLUMNS}

    def form_valid(self, form):
        try:
            with transaction.atomic():
                result = import_products(form.cleaned_data["file"], user=self.request.user)
                if not result.errors:
                    summary = f"{result.added:,} added, {result.updated:,} updated"
                    record(self.request, "imported", "Products from Excel", summary)
        except ImportProblem as problem:
            form.add_error("file", str(problem))
            return self.form_invalid(form)
        if result.errors:
            return self.render_to_response(
                self.get_context_data(
                    form=form, errors=result.errors[:50], error_count=len(result.errors)
                )
            )
        messages.success(self.request, f"Import finished: {summary}.")
        return redirect(self.success_url)


class ImportTemplateView(PermissionRequiredMixin, View):
    """An Excel file with the right columns and one example row."""

    permission_required = "accounts.manage_products"

    def get(self, request) -> HttpResponse:
        columns = [
            Column(name, lambda row, index=index: row[index], "general")
            for index, name in enumerate(COLUMNS)
        ]
        return workbook_response("Product import", Table(columns, [EXAMPLE]))


# Categories, units and warehouses


class CategoryMixin:
    permission_required = "accounts.manage_products"
    model = Category
    form_class = CategoryForm
    noun = "category"
    list_url = "category_list"
    delete_url = "category_delete"


class CategoryListPage(ListPage):
    permission_required = "accounts.manage_products"
    model = Category
    title = "Categories"
    intro = "Groups that make products easier to find and compare."
    empty = "No categories yet."
    search_fields = ("name", "description")

    def get_rows(self):
        return Category.objects.annotate(count=Count("products")).order_by("name")

    def get_buttons(self):
        return [("Add category", reverse("category_add"), "plus")]

    def get_columns(self):
        return [
            Column("Category", "name", link=edit_link("category_edit"), sub="description"),
            Column(
                "Products",
                "count",
                "number",
                link=lambda c: f"{reverse('products')}?category={c.pk}",
            ),
            Actions(lambda c: ("Edit", reverse("category_edit", args=[c.pk]))),
        ]


class CategoryAddPage(CategoryMixin, AddPage):
    pass


class CategoryEditPage(CategoryMixin, EditPage):
    pass


class CategoryDeletePage(CategoryMixin, DeletePage):
    form_class = DeletePage.form_class


class UnitMixin:
    permission_required = "accounts.manage_products"
    model = Unit
    form_class = UnitForm
    noun = "unit"
    list_url = "unit_list"
    delete_url = "unit_delete"


class UnitListPage(ListPage):
    permission_required = "accounts.manage_products"
    model = Unit
    title = "Units"
    intro = "How products are counted, such as pieces or boxes."
    empty = "No units yet."
    search_fields = ("name", "abbreviation")

    def get_rows(self):
        return Unit.objects.annotate(count=Count("products")).order_by("name")

    def get_buttons(self):
        return [("Add unit", reverse("unit_add"), "plus")]

    def get_columns(self):
        return [
            Column("Unit", "name", link=edit_link("unit_edit")),
            Column("Abbreviation", "abbreviation"),
            Column("Products", "count", "number"),
            Actions(lambda unit: ("Edit", reverse("unit_edit", args=[unit.pk]))),
        ]


class UnitAddPage(UnitMixin, AddPage):
    pass


class UnitEditPage(UnitMixin, EditPage):
    pass


class UnitDeletePage(UnitMixin, DeletePage):
    form_class = DeletePage.form_class


def warehouses_with_stock():
    """Warehouses with the number of products and units in them, and their value."""
    return Warehouse.objects.annotate(
        count=Count("levels", filter=Q(levels__quantity__gt=0)),
        units=Coalesce(Sum("levels__quantity"), 0),
        value=Coalesce(
            Sum(F("levels__quantity") * F("levels__product__cost"), output_field=MONEY),
            0,
            output_field=MONEY,
        ),
    ).order_by("name")


class WarehouseMixin:
    permission_required = "accounts.manage_warehouses"
    model = Warehouse
    form_class = WarehouseForm
    noun = "warehouse"
    list_url = "warehouse_list"
    delete_url = "warehouse_delete"


class WarehouseListPage(ListPage):
    permission_required = "accounts.manage_warehouses"
    model = Warehouse
    title = "Warehouses"
    intro = "The places where you keep stock."
    search_fields = ("name", "address")

    def get_rows(self):
        return warehouses_with_stock()

    def get_buttons(self):
        buttons = [("Add warehouse", reverse("warehouse_add"), "plus")]
        if self.request.user.has_perm("accounts.transfer_stock"):
            buttons.append(
                ("Transfer stock", reverse("transfer_add"), "arrow-left-right")
            )
        return buttons

    def get_columns(self):
        return [
            Column("Warehouse", "name", link=edit_link("warehouse_edit"), sub="address"),
            Column("Products", "count", "number"),
            Column("Units", "units", "number"),
            Column("Stock value", "value", "money"),
            Column(
                "Status",
                lambda w: "Open" if w.is_active else "Closed",
                "tag",
                colour=lambda w: "green" if w.is_active else "grey",
            ),
            Actions(
                lambda w: ("View stock", f"{reverse('stock_list')}?warehouse={w.pk}"),
                lambda w: ("Edit", reverse("warehouse_edit", args=[w.pk])),
            ),
        ]


class WarehouseAddPage(WarehouseMixin, AddPage):
    pass


class WarehouseEditPage(WarehouseMixin, EditPage):
    pass


class WarehouseDeletePage(WarehouseMixin, DeletePage):
    form_class = DeletePage.form_class


# Inventory management


class InventoryPage(ListPage):
    permission_required = "accounts.monitor_inventory"

    def get_buttons(self):
        user = self.request.user
        buttons = []
        if user.has_perm("accounts.transfer_stock"):
            buttons.append(
                ("Transfer stock", reverse("transfer_add"), "arrow-left-right")
            )
        if user.has_perm("accounts.adjust_stock"):
            buttons.append(
                ("Adjust stock", reverse("adjustment_add"), "sliders-horizontal")
            )
        return buttons

    def get_context_data(self, **kwargs):
        current = self.request.resolver_match.url_name
        return super().get_context_data(
            sections=[
                (label, reverse(name), name == current) for label, name in INVENTORY_TABS
            ],
            **kwargs,
        )


class StockListPage(StockTabsMixin, InventoryPage):
    model = Product
    title = "Inventory management"
    intro = "What you have, where it is, and what it is worth."
    empty = "No products yet."
    filter_form = StockFilterForm
    search_help = "Name, SKU, barcode or category"
    export = True

    def get_columns(self):
        restock = self.request.user.has_perm("accounts.process_purchases")
        return [
            Column(
                "Product",
                "name",
                link=Product.get_absolute_url,
                sub="sku",
                sub_label="SKU",
            ),
            Column("Category", lambda p: p.category.name if p.category else ""),
            Column("Stock", "stock", "number"),
            Column("Low at", "reorder_level", "number"),
            Column("Average cost", "cost", "money"),
            Column("Stock value", "stock_value", "money"),
            status_column(),
            restock
            and Actions(
                lambda p: p.is_active
                and ("Restock", f"{reverse('purchase_add')}?product={p.pk}")
            ),
        ]


def movement_columns(user, *, with_product=True):
    return [
        Column("When", "created_at", "datetime"),
        with_product
        and Column(
            "Product",
            "product.name",
            link=lambda m: m.product.get_absolute_url(),
            sub="product.sku",
            sub_label="SKU",
        ),
        Column("Type", "get_kind_display", sub="note", sub_label="Note"),
        Column("Warehouse", "warehouse.name"),
        Column("Quantity", "quantity", "signed"),
        Column("Stock after", "balance", "number"),
        Column(
            "Document", "reference", link=lambda m: reference_url(m.reference, user)
        ),
        Column("Person", "created_by"),
    ]


class MovementListPage(InventoryPage):
    model = StockMovement
    title = "Stock movements"
    intro = "Every change in stock, newest first."
    empty = "No stock has moved yet."
    filter_form = MovementFilterForm
    search_fields = ("product__name", "product__sku", "reference", "note")
    search_help = "Product, SKU, document or note"
    export = True

    def get_rows(self):
        return StockMovement.objects.select_related("product", "warehouse", "created_by")

    def apply_filters(self, rows, values):
        for name in ("kind", "warehouse"):
            if name in values:
                rows = rows.filter(**{name: values[name]})
        return in_period(rows, values)

    def get_columns(self):
        return movement_columns(self.request.user)


class TransferListPage(InventoryPage):
    model = Transfer
    title = "Stock transfers"
    intro = "Stock moved from one warehouse to another."
    empty = "No transfers yet."
    search_fields = ("source__name", "destination__name", "note")
    search_help = "Number, warehouse or note"

    def get_rows(self):
        return (
            Transfer.objects.select_related("source", "destination", "created_by")
            .annotate(units=Sum("lines__quantity"))
            .order_by("-created_at", "-pk")
        )

    def get_columns(self):
        return [
            Column("Transfer", "number", link=Transfer.get_absolute_url, sub="note"),
            Column("Date", "created_at", "datetime"),
            Column("From", "source.name"),
            Column("To", "destination.name"),
            Column("Units", "units", "number"),
            Column("Person", "created_by"),
        ]


class TransferAddPage(DocumentPage):
    permission_required = "accounts.transfer_stock"
    form_class = TransferForm
    lines_class = TransferLines
    title = "Transfer stock"
    intro = "Stock leaves one warehouse and arrives in the other as soon as you save."
    submit_label = "Transfer stock"
    cancel_url = reverse_lazy("transfer_list")
    stock_field = "source"
    success_message = "{document} was saved. Both warehouses are up to date."

    def save(self, form, lines):
        data = form.cleaned_data
        return transfer(
            source=data["source"],
            destination=data["destination"],
            note=data["note"],
            lines=lines,
            user=self.request.user,
        )

    def get_context_data(self, **kwargs):
        if Warehouse.objects.filter(is_active=True).count() < 2:
            kwargs["blocked"] = "You need at least two open warehouses to transfer stock."
            if self.request.user.has_perm("accounts.manage_warehouses"):
                kwargs["blocked_url"] = reverse("warehouse_add")
                kwargs["blocked_label"] = "Add warehouse"
        return super().get_context_data(**kwargs)


class TransferDetailPage(PermissionRequiredMixin, DetailView):
    permission_required = "accounts.monitor_inventory"
    template_name = "inventory/transfer_detail.html"
    queryset = Transfer.objects.select_related("source", "destination", "created_by")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            table=Table(
                [
                    Column(
                        "Product",
                        "product.name",
                        link=lambda line: line.product.get_absolute_url(),
                        sub="product.sku",
                    ),
                    Column("Quantity", "quantity", "number"),
                ],
                self.object.lines.select_related("product"),
            ),
            **kwargs,
        )


class AdjustmentPage(PermissionRequiredMixin, FormView):
    permission_required = "accounts.adjust_stock"
    form_class = AdjustmentForm
    template_name = "core/form.html"
    extra_context = {
        "title": "Adjust stock",
        "intro": "Correct the count when goods are damaged, lost or found.",
        "submit_label": "Adjust stock",
        "cancel_url": reverse_lazy("stock_list"),
    }

    def get_initial(self):
        return {"product": self.request.GET.get("product")}

    def form_valid(self, form):
        product = form.cleaned_data["product"]
        entry = Entry(product, form.cleaned_data["warehouse"], form.signed_quantity)
        try:
            with transaction.atomic():
                (movement,) = post(
                    kind=Kind.ADJUSTMENT,
                    entries=[entry],
                    user=self.request.user,
                    note=form.full_note,
                )
                record(
                    self.request,
                    "adjusted stock",
                    product,
                    f"{movement.quantity:+,} in {entry.warehouse}. {form.full_note}",
                )
        except StockError as error:
            form.add_error("quantity", str(error))
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"{product} now has {movement.balance:,} in {entry.warehouse}.",
        )
        return redirect("stock_movements")
