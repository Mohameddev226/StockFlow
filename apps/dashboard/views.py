from django.contrib.auth.mixins import UserPassesTestMixin
from django.contrib.humanize.templatetags.humanize import intcomma
from django.db.models import F, Sum
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.generic import TemplateView

from apps.accounts.roles import Role
from apps.core.links import reference_url
from apps.expenses.models import Expense
from apps.inventory.models import (
    MONEY,
    Product,
    StockLevel,
    StockMovement,
    StockStatus,
    Transfer,
)
from apps.inventory.views import warehouses_with_stock
from apps.public.templatetags.ui import money
from apps.reports.periods import daily_sales
from apps.trading.forms import PurchaseFilterForm
from apps.trading.models import Customer, Purchase, Sale, SaleLine, Supplier

from .icons import ICONS
from .metrics import (
    PERIODS,
    first_day,
    purchases_total,
    sales_chart,
    sales_figures,
    top_products,
)
from .navigation import allowed

HOME_BY_ROLE = {
    Role.ADMINISTRATOR: "dashboard_admin",
    Role.MANAGER: "dashboard_inventory",
    Role.STAFF: "dashboard_sales",
}

AWAITING = f"status={PurchaseFilterForm.AWAITING}"

# (label, page, query, icon, any of these permissions)
QUICK_ACTIONS = [
    ("Add Product", "product_add", "", "add", ("manage_products",)),
    ("Record Sale", "sale_add", "", "cart", ("record_sales",)),
    ("Receive Stock", "purchase_list", AWAITING, "receive", ("process_purchases",)),
    ("Add Purchase", "purchase_add", "", "order", ("process_purchases",)),
    ("Transfer Stock", "transfer_add", "", "move", ("transfer_stock",)),
    ("Add Supplier", "supplier_add", "", "supplier", ("manage_suppliers",)),
    ("View Reports", "report_index", "", "report", ("view_reports",)),
]
STAFF_ACTIONS = [
    QUICK_ACTIONS[1],
    ("Add Customer", "customer_add", "", "customer", ("manage_customers",)),
    ("View Products", "products", "", "product", ("view_products",)),
]

# How many rows the lists show, and up to how many products "Your Stock" draws.
ROWS = 5
BOXES = 24

Kind = StockMovement.Kind
# What happened to the units, when they came in and when they went out.
MOVED = {
    Kind.OPENING: ("added as opening stock", ""),
    Kind.PURCHASE: ("received", ""),
    Kind.SALE: ("", "sold"),
    Kind.SALE_RETURN: ("returned by a customer", ""),
    Kind.PURCHASE_RETURN: ("", "sent back to the supplier"),
    Kind.TRANSFER: ("moved", "moved"),
    Kind.ADJUSTMENT: ("added by an adjustment", "taken off by an adjustment"),
}


def dashboard(request):
    """Send each user to the workspace for their role."""
    return redirect(HOME_BY_ROLE[request.user.role])


def link(page, *args, **query):
    return reverse(page, args=args) + (f"?{urlencode(query)}" if query else "")


def count_of(number, singular, plural=None):
    return f"{number:,} {singular if number == 1 else plural or singular + 's'}"


class WorkspaceView(UserPassesTestMixin, TemplateView):
    """The dashboard. What it shows depends on the user's own permissions."""

    template_name = "dashboard/index.html"
    role = None

    def test_func(self):
        return self.request.user.role == self.role or self.can("manage_system_settings")

    def can(self, permission):
        return self.request.user.has_perm(f"accounts.{permission}")

    def get_context_data(self, **kwargs):
        user = self.request.user
        requested = self.request.GET.get("days", "")
        days = next((days for days in PERIODS if str(days) == requested), PERIODS[0])
        self.products = Product.objects.active()
        lines = SaleLine.objects.visible_to(user)
        self.today = timezone.localdate()
        # The pages behind the figures open with the same dates.
        self.period = {"start": first_day(days), "end": self.today}
        self.sales = sales_figures(lines, days)
        self.sales_today = sales_figures(lines, 1)
        self.counts = self.products.stock_counts()
        series = daily_sales(
            lines, self.period["start"], self.today, profit=self.can("view_reports")
        )
        actions = QUICK_ACTIONS if self.can("monitor_inventory") else STAFF_ACTIONS
        # A new store sees how to start. That ends with its first sale, whoever
        # recorded it.
        steps = None if Sale.objects.exists() else self.get_steps()
        return super().get_context_data(
            steps=steps,
            steps_done=sum(1 for step in steps or [] if step["done"]),
            periods=PERIODS,
            sales=self.sales,
            series=series,
            chart=sales_chart(series),
            top_products=top_products(lines, days),
            top_products_url=self.can("view_reports")
            and link("report", "products", **self.period),
            all_sales=self.can("view_reports"),
            counts=self.counts,
            cards=self.get_cards(days),
            actions=[
                (label, f"{reverse(page)}?{query}" if query else reverse(page), ICONS[icon])
                for label, page, query, icon, permissions in actions
                if allowed(user, permissions)
            ],
            attention=self.products.with_stock()
            .exclude(stock_status=StockStatus.IN)
            .order_by("stock", "name")[:ROWS],
            recent_sales=Sale.objects.visible_to(user)
            .with_totals()
            .select_related("customer")[:ROWS],
            recent_purchases=self.recent_purchases(),
            recent_movements=self.recent_movements(),
            warehouses=self.can("monitor_inventory") and warehouses_with_stock(),
            boxes=self.get_boxes(),
            **kwargs,
        )

    def get_steps(self):
        """What a new store does first. The first open step gets the button."""
        total, units = self.counts["total"], self.counts["units"]
        product = self.products.first()
        suppliers = Supplier.objects.count()
        supplier = Supplier.objects.first()
        received = StockMovement.objects.filter(quantity__gt=0).exists()
        if Purchase.objects.awaiting().exists():
            receive_url = f"{reverse('purchase_list')}?{AWAITING}"
        else:
            receive_url = link("purchase_add", **({"product": product.pk} if product else {}))
        managers = "An inventory manager or administrator does this."
        steps = [
            {
                "title": "Add a product",
                "done": f"{product.name} is in your list."
                if total == 1
                else total and f"{total:,} products are in your list.",
                "text": "Save what you sell.",
                "button": ("Add Product", reverse("product_add")),
                "also": ("Import from Excel", reverse("product_import")),
                "permission": "manage_products",
                "who": managers,
            },
            {
                "title": "Add a supplier",
                "done": f"{supplier.name} is in your list."
                if suppliers == 1
                else suppliers and f"{suppliers:,} suppliers are in your list.",
                "text": "Save who you buy from.",
                "button": ("Add Supplier", reverse("supplier_add")),
                "permission": "manage_suppliers",
                "who": managers,
            },
            {
                "title": "Receive stock",
                "done": received and f"You have {count_of(units, 'unit')} in stock.",
                "text": "Goods you buy go into your stock."
                if not total
                else f"{product.name if total == 1 else 'Every product'} has 0 units now.",
                "button": ("Receive Stock", receive_url),
                "permission": "process_purchases",
                "who": managers,
            },
            {
                "title": "Record a sale",
                "done": False,
                "text": "Your first sale shows here.",
                "button": ("Record Sale", reverse("sale_add")),
                "permission": "record_sales",
                "who": "A salesperson or administrator does this.",
            },
        ]
        for step in steps:
            step["allowed"] = self.can(step["permission"])
            if step["done"] and not step["allowed"]:
                step["done"] = "This is ready."
        next(step for step in steps if not step["done"])["is_current"] = True
        return steps

    def get_cards(self, days):
        """The figures, each with the page behind it, for what this user may see."""
        sales, counts = self.sales, self.counts
        everything = self.can("view_reports")
        in_period = f"in the last {days} days"
        cards = {
            "products": {
                "label": "Product" if counts["total"] == 1 else "Products",
                "value": intcomma(counts["total"]),
                "note": f"{counts['in']:,} well stocked",
                "url": reverse("products"),
            },
            "today": self.sales_card(
                self.sales_today,
                "vs yesterday by this time",
                "today",
                {"start": self.today, "end": self.today},
            ),
            "sales": self.sales_card(
                sales, f"vs previous {days} days", in_period, self.period
            ),
        }
        if self.can("monitor_inventory"):
            # Includes products that are no longer sold but still in a warehouse.
            stock = StockLevel.objects.aggregate(
                units=Sum("quantity", default=0),
                value=Sum(
                    F("quantity") * F("product__cost"), default=0, output_field=MONEY
                ),
            )
            cards["stock"] = {
                "label": "Stock value",
                "value": money(stock["value"]),
                "note": f"{count_of(stock['units'], 'unit')} at cost price",
                "url": reverse("stock_list"),
            }
        if self.can("process_purchases"):
            cards["purchases"] = {
                "value": money(purchases_total(days)),
                "note": f"received {in_period}",
                "url": link("purchase_list", **self.period),
            }
        if everything:
            report = link("report", "sales", **self.period)
            cards["cost"] = {"value": money(sales["cost"]), "url": report}
            cards["gross_profit"] = {"value": money(sales["profit"]), "url": report}
        if everything and self.can("manage_expenses"):
            expenses = Expense.objects.in_period(self.period["start"], self.today).total()
            cards["expenses"] = {
                "value": money(expenses),
                "url": link("expense_list", **self.period),
            }
            cards["net_profit"] = {
                "value": money(sales["profit"] - expenses),
                "url": link("report", "net-profit", **self.period),
            }
        if self.can("manage_suppliers"):
            suppliers = Supplier.objects.count()
            waiting = Purchase.objects.awaiting().count()
            cards["suppliers"] = {
                "label": "Supplier" if suppliers == 1 else "Suppliers",
                "value": intcomma(suppliers),
                "note": f"{count_of(waiting, 'order')} waiting",
                "url": reverse("supplier_list"),
            }
        if everything or self.can("manage_customers"):
            customers = Customer.objects.count()
            unpaid = Sale.objects.visible_to(self.request.user).filter(paid_at=None)
            cards["customers"] = {
                "label": "Customer" if customers == 1 else "Customers",
                "value": intcomma(customers),
                "note": f"{count_of(unpaid.count(), 'sale')} not paid yet",
                "url": reverse("customer_list")
                if self.can("manage_customers")
                else link("report", "customers", **self.period),
            }
        return cards

    def sales_card(self, sales, compared, when, period):
        change = sales["change"]
        return {
            "value": money(sales["total"]),
            "change": change,
            "fall": abs(change or 0),
            "note": compared
            if change is not None
            else f"{count_of(sales['count'], 'sale')} {when}",
            "url": link("sale_list", **period)
            if self.can("record_sales")
            else link("report", "sales", **period),
        }

    def get_boxes(self):
        """One product per box, the well stocked ones first, and their places."""
        if not self.can("monitor_inventory") or not 0 < self.counts["total"] <= BOXES:
            return None
        order = [StockStatus.IN, StockStatus.LOW, StockStatus.OUT]
        products = sorted(
            self.products.with_stock().order_by("name"),
            key=lambda product: order.index(product.stock_status),
        )
        # Boxes get smaller, not more rows, in a store with more products.
        across = 6 if len(products) <= 12 else 8
        rows = -(-len(products) // across)
        return {
            "width": 136 * across - 16,
            "height": 160 * rows - 16,
            "products": [
                {
                    "product": product,
                    "x": 60 + 136 * (number % across),
                    "y": 160 * (number // across),
                }
                for number, product in enumerate(products)
            ],
        }

    def recent_purchases(self):
        if not self.can("process_purchases"):
            return None
        return Purchase.objects.with_totals().select_related("supplier")[:ROWS]

    def recent_movements(self):
        if not self.can("monitor_inventory"):
            return None
        # A transfer is two movements, out and in. It is one line here.
        movements = list(
            StockMovement.objects.exclude(
                kind=Kind.TRANSFER, quantity__gt=0
            ).select_related("product", "warehouse")[:ROWS]
        )
        transfers = Transfer.objects.select_related("destination").in_bulk(
            {Transfer.key_from(m.reference) for m in movements if m.kind == Kind.TRANSFER}
        )
        return [self.movement_row(movement, transfers) for movement in movements]

    def movement_row(self, movement, transfers):
        place, badge = str(movement.warehouse), "in" if movement.quantity > 0 else "out"
        if movement.kind == Kind.TRANSFER:
            badge = "move"
            if transfer := transfers.get(Transfer.key_from(movement.reference)):
                place = f"{place} to {transfer.destination}"
        happened = MOVED[movement.kind][movement.quantity < 0]
        return {
            "text": f"{abs(movement.quantity):,} {movement.product} {happened}",
            "place": place,
            "date": movement.created_at,
            "badge": badge,
            "icon": ICONS[badge],
            "url": reference_url(movement.reference, self.request.user)
            or movement.product.get_absolute_url(),
        }
