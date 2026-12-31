from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.formats import date_format

from apps.public.templatetags.ui import money
from apps.trading.models import SaleLine


def day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def day_end(day):
    return timezone.make_aware(datetime.combine(day, time.max))


def daily_sales(lines, first, last, *, profit=False):
    """Sales per day from ``first`` to ``last``, in the form the chart reads.

    ``profit`` adds the gross profit of each day. The page receives everything
    that is returned here, so leave it out for people who may not see costs.
    """
    found = {
        row["day"]: row
        for row in lines.in_period(day_start(first), day_end(last))
        .order_by()
        .annotate(day=TruncDate("sale__created_at"))
        .values("day")
        .annotate(revenue=SaleLine.REVENUE, cost=SaleLine.COST)
    }
    nothing = {"revenue": Decimal(0), "cost": Decimal(0)}
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    series = []
    for day in days:
        row = found.get(day, nothing)
        point = {
            "label": date_format(day, "D" if len(days) <= 7 else "M j"),
            "date": date_format(day, "D, M j, Y"),
            "amount": float(row["revenue"]),
            "text": money(row["revenue"]),
        }
        if profit:
            earned = row["revenue"] - row["cost"]
            point |= {"profit": float(earned), "profit_text": money(earned)}
        series.append(point)
    return series
