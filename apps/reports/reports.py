"""Each report turns the filters into one table, for the page and for Excel."""

from django.db.models import Count, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDate
from django.urls import reverse

from apps.core.tables import Column, Table
from apps.expenses.models import Expense
from apps.inventory.models import MONEY, Product, StockStatus
from apps.trading.models import PurchaseLine, SaleLine, total

from .periods import day_end, day_start

SOLD = Sum(F("quantity") - F("returned"))


def percent(part, whole):
    return round(part / whole * 100, 1) if whole else None


def sales_by_product(lines):
    """Units and sales of each product, best first."""
    return (
        lines.order_by()
        .values(key=F("product"), name=F("product__name"), sku=F("product__sku"))
        .annotate(units=SOLD, revenue=SaleLine.REVENUE)
        .order_by("-revenue", "name", "key")
    )


def with_profit(rows):
    """Add profit and margin to rows that have revenue and cost."""
    rows = list(rows)
    for row in rows:
        row["profit"] = row["revenue"] - row["cost"]
        row["margin"] = percent(row["profit"], row["revenue"])
    return rows


def profit_columns():
    return [
        Column("Sales", "revenue", "money"),
        Column("Cost", "cost", "money"),
        Column("Gross profit", "profit", "money"),
        Column("Margin", "margin", "percent"),
    ]


def profit_totals(rows):
    revenue = sum(row["revenue"] for row in rows)
    cost = sum(row["cost"] for row in rows)
    return {
        "Sales": revenue,
        "Cost": cost,
        "Gross profit": revenue - cost,
        "Margin": percent(revenue - cost, revenue),
    }


def add_up(rows, *names):
    return {label: sum(row[name] for row in rows) for label, name in names}


class Report:
    slug = ""
    title = ""
    intro = ""
    icon = "chart-column"
    has_dates = True
    has_warehouse = False
    has_chart = False
    # Needed on top of access to reports.
    permission = ""
    note = (
        "Returned goods are taken off the day of the original sale or purchase. "
        "Cost is the average cost at the moment of sale."
    )

    def allows(self, user):
        return not self.permission or user.has_perm(self.permission)

    def lines(self, start, end):
        return SaleLine.objects.in_period(day_start(start), day_end(end)).order_by()

    def table(self, *, start, end, warehouse=None):
        raise NotImplementedError


class SalesReport(Report):
    slug = "sales"
    title = "Sales and profit"
    intro = "Sales, cost and gross profit for each day."
    icon = "trending-up"
    has_chart = True

    def table(self, *, start, end, warehouse=None):
        rows = with_profit(
            self.lines(start, end)
            .annotate(day=TruncDate("sale__created_at"))
            .values("day")
            .annotate(
                count=Count("sale", distinct=True),
                units=SOLD,
                revenue=SaleLine.REVENUE,
                cost=SaleLine.COST,
            )
            .order_by("-day")
        )
        columns = [
            Column("Day", "day", "date"),
            Column("Number of sales", "count", "number"),
            Column("Units", "units", "number"),
            *profit_columns(),
        ]
        counted = add_up(rows, ("Number of sales", "count"), ("Units", "units"))
        return Table(columns, rows, {**counted, **profit_totals(rows)})


class NetProfitReport(Report):
    slug = "net-profit"
    title = "Net profit"
    intro = "What is left of your sales after the cost of goods and your expenses."
    icon = "wallet"
    permission = "accounts.manage_expenses"
    note = (
        f"{Report.note} An expense counts in full on its own date, so a month "
        "of rent or salaries can make a short period look like a loss."
    )

    def table(self, *, start, end, warehouse=None):
        sales = self.lines(start, end).aggregate(
            revenue=SaleLine.REVENUE, cost=SaleLine.COST
        )
        expenses = (
            Expense.objects.in_period(start, end)
            .order_by()
            .values("category")
            .annotate(amount=total("amount"))
            .order_by("-amount", "category")
        )
        rows = [
            {"item": "Sales", "amount": sales["revenue"]},
            {"item": "Cost of the goods sold", "amount": -sales["cost"]},
        ]
        labels = dict(Expense.Category.choices)
        for expense in expenses:
            category = expense["category"]
            query = f"category={category}&start={start}&end={end}"
            rows.append(
                {
                    "item": labels.get(category, category),
                    "amount": -expense["amount"],
                    "url": f"{reverse('expense_list')}?{query}",
                }
            )
        if not any(row["amount"] for row in rows):
            rows = []
        columns = [
            Column("Item", "item", link=lambda row: row.get("url")),
            Column("Amount", "amount", "money"),
        ]
        net = sum(row["amount"] for row in rows)
        return Table(columns, rows, {"Amount": net} if rows else {}, "Net profit")


class ProductSalesReport(Report):
    slug = "products"
    title = "Sales by product"
    intro = "Which products sell most, and what they earn."
    icon = "package"

    def table(self, *, start, end, warehouse=None):
        rows = with_profit(
            sales_by_product(self.lines(start, end)).annotate(cost=SaleLine.COST)
        )
        columns = [
            Column("Product", "name", sub="sku", sub_label="SKU"),
            Column("Units", "units", "number"),
            *profit_columns(),
        ]
        return Table(
            columns, rows, {**add_up(rows, ("Units", "units")), **profit_totals(rows)}
        )


class CustomerReport(Report):
    slug = "customers"
    title = "Sales by customer"
    intro = "Who buys most, and who still has to pay."
    icon = "contact"

    def table(self, *, start, end, warehouse=None):
        unpaid = total(
            (F("quantity") - F("returned")) * F("unit_price"),
            filter=Q(sale__paid_at__isnull=True),
        )
        rows = list(
            self.lines(start, end)
            .values(customer=F("sale__customer__name"), key=F("sale__customer"))
            .annotate(
                count=Count("sale", distinct=True),
                revenue=SaleLine.REVENUE,
                unpaid=unpaid,
            )
            .order_by("-revenue", "customer")
        )
        columns = [
            Column("Customer", lambda row: row["customer"] or "Walk-in customers"),
            Column("Number of sales", "count", "number"),
            Column("Sales", "revenue", "money"),
            Column("Not paid yet", "unpaid", "money"),
        ]
        names = [
            ("Number of sales", "count"),
            ("Sales", "revenue"),
            ("Not paid yet", "unpaid"),
        ]
        return Table(columns, rows, add_up(rows, *names) if rows else {})


class PurchaseReport(Report):
    slug = "purchases"
    title = "Purchases by supplier"
    intro = "What you ordered, received and sent back."
    icon = "truck"

    def table(self, *, start, end, warehouse=None):
        rows = list(
            PurchaseLine.objects.filter(
                purchase__created_at__gte=day_start(start),
                purchase__created_at__lte=day_end(end),
            )
            .exclude(purchase__status="cancelled")
            .order_by()
            .values(supplier=F("purchase__supplier__name"), key=F("purchase__supplier"))
            .annotate(
                count=Count("purchase", distinct=True),
                ordered=total(F("quantity") * F("unit_cost")),
                received_value=total(F("received") * F("unit_cost")),
                returned_value=total(F("returned") * F("unit_cost")),
                value=PurchaseLine.VALUE,
            )
            .order_by("-value", "supplier")
        )
        columns = [
            Column("Supplier", lambda row: row["supplier"] or "Not recorded"),
            Column("Purchases", "count", "number"),
            Column("Ordered", "ordered", "money"),
            Column("Received", "received_value", "money"),
            Column("Returned", "returned_value", "money"),
            Column("Received and kept", "value", "money"),
        ]
        names = [
            ("Purchases", "count"),
            ("Ordered", "ordered"),
            ("Received", "received_value"),
            ("Returned", "returned_value"),
            ("Received and kept", "value"),
        ]
        return Table(columns, rows, add_up(rows, *names) if rows else {})


class StockReport(Report):
    slug = "stock"
    title = "Stock value"
    intro = "What your stock cost, and what it would sell for, right now."
    icon = "coins"
    has_dates = False
    has_warehouse = True

    def table(self, *, start, end, warehouse=None):
        rows = list(
            Product.objects.with_stock(warehouse)
            .with_value()
            .annotate(
                retail=ExpressionWrapper(F("stock") * F("price"), output_field=MONEY)
            )
            .filter(stock__gt=0)
            .select_related("category", "unit")
            .order_by("-stock_value", "name")
        )
        columns = [
            Column("Product", "name", sub="sku", sub_label="SKU"),
            Column("Category", lambda p: p.category.name if p.category else ""),
            Column("Stock", "stock", "number"),
            Column("Average cost", "cost", "money"),
            Column("Stock value", "stock_value", "money"),
            Column("Selling value", "retail", "money"),
        ]
        totals = {
            "Stock": sum(product.stock for product in rows),
            "Stock value": sum(product.stock_value for product in rows),
            "Selling value": sum(product.retail for product in rows),
        }
        return Table(columns, rows, totals if rows else {})


class LowStockReport(Report):
    slug = "low-stock"
    title = "Low stock"
    intro = "Products to order again."
    icon = "triangle-alert"
    has_dates = False

    def table(self, *, start, end, warehouse=None):
        rows = (
            Product.objects.active()
            .with_stock()
            .exclude(stock_status=StockStatus.IN)
            .select_related("category")
            .order_by("stock", "name")
        )
        return Table(
            [
                Column("Product", "name", sub="sku", sub_label="SKU"),
                Column("Category", lambda p: p.category.name if p.category else ""),
                Column("Stock", "stock", "number"),
                Column("Low at", "reorder_level", "number"),
                Column("Average cost", "cost", "money"),
                Column(
                    "Status",
                    "stock_status_label",
                    "tag",
                    colour=lambda p: StockStatus(p.stock_status).colour,
                ),
            ],
            list(rows),
        )


REPORTS = {
    report.slug: report
    for report in (
        SalesReport(),
        NetProfitReport(),
        ProductSalesReport(),
        CustomerReport(),
        PurchaseReport(),
        StockReport(),
        LowStockReport(),
    )
}
