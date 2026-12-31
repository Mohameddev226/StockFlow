"""Figures for the dashboard, calculated from recorded documents."""

from datetime import timedelta
from math import floor, log10

from django.db.models import Count
from django.utils import timezone

from apps.public.templatetags.ui import money
from apps.reports.periods import day_start
from apps.reports.reports import sales_by_product
from apps.trading.models import PurchaseLine, SaleLine

PERIODS = (7, 30, 90)
TOP_PRODUCTS = 5


def first_day(days):
    """The first of the last ``days`` days, today included."""
    return timezone.localdate() - timedelta(days=days - 1)


def sales_figures(lines, days):
    """Sales in the last ``days`` days, today included."""
    now = timezone.now()
    start = day_start(first_day(days))
    span = timedelta(days=days)

    current = lines.in_period(start, now).aggregate(
        revenue=SaleLine.REVENUE,
        cost=SaleLine.COST,
        count=Count("sale", distinct=True),
    )
    # Today is not over yet, so the earlier period stops at the same time of day.
    before = lines.in_period(start - span, now - span).aggregate(
        revenue=SaleLine.REVENUE
    )["revenue"]
    total = current["revenue"]
    profit = total - current["cost"]
    return {
        "days": days,
        "total": total,
        "count": current["count"],
        "cost": current["cost"],
        "profit": profit,
        "margin": round(profit / total * 100) if total else None,
        "change": round((total - before) / before * 100) if before else None,
    }


def purchases_total(days):
    """Goods received and kept from purchases made in the period."""
    return PurchaseLine.objects.filter(
        purchase__created_at__gte=day_start(first_day(days))
    ).aggregate(value=PurchaseLine.VALUE)["value"]


def top_products(lines, days):
    """The products with the highest sales. ``share`` is relative to the first."""
    sold = sales_by_product(lines.in_period(day_start(first_day(days)), timezone.now()))
    rows = list(sold.filter(units__gt=0)[:TOP_PRODUCTS])
    highest = rows[0]["revenue"] if rows else 0
    for row in rows:
        row["share"] = round(row["revenue"] / highest * 100) if highest else 0
    return rows


# Tops of the scale that can be halved into another easy number.
SCALE = (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)
# Days between two dates under the chart, for each period.
DAYS_BETWEEN_LABELS = {30: 7, 90: 21}


def scale_top(highest):
    """The round number at the top of the chart, just above the highest day."""
    if highest <= 0:
        return 1
    power = 10 ** floor(log10(highest))
    return next(step * power for step in SCALE if step * power >= highest)


def scale_label(value, top):
    for size, letter in ((1_000_000, "M"), (1000, "K")):
        # Long amounts do not fit beside the chart.
        if value and top >= 100_000 and top >= size:
            return f"{money(value / size)}{letter}"
    return money(value)


def sales_chart(series):
    """The chart of ``daily_sales``: one column per day, with heights in percent.

    A column is as high as the sales of that day. Its lower part is the gross
    profit, when ``series`` has it, and the rest is what the goods cost.
    """
    amounts = [day["amount"] for day in series]
    highest = max(amounts)
    top = scale_top(highest)
    # The last of the best days gets its amount written above it.
    best = len(amounts) - 1 - amounts[::-1].index(highest) if highest > 0 else None
    between = DAYS_BETWEEN_LABELS.get(len(series), 1)
    columns = []
    for number, day in enumerate(series):
        # Goods sold below their cost have no profit to draw.
        gross = max(day.get("profit", 0), 0)
        from_end = len(series) - 1 - number
        at = (number + 0.5) / len(series) * 100
        columns.append(
            {
                "date": day["date"],
                "label": "Today" if from_end == 0 else day["label"],
                "has_label": from_end % between == 0,
                "sales": day["text"],
                "gross_profit": day.get("profit_text"),
                "cost_height": f"{(day['amount'] - gross) / top * 100:.2f}",
                "gross_height": f"{gross / top * 100:.2f}",
                "at": f"{at:.2f}",
                # Which way a long amount above the column may grow.
                "edge": "start" if at < 25 else "end" if at > 75 else "",
                "is_best": number == best,
            }
        )
    scale = [scale_label(value, top) for value in (top, top / 2, 0)]
    return {
        "columns": columns,
        "scale": scale,
        "scale_width": max(map(len, scale)),
        "many": len(series) > 7,
    }
