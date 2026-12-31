from datetime import timedelta

from django import forms
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.forms import PlainFieldsMixin
from apps.company.models import Company
from apps.core.excel import workbook_response
from apps.core.forms import DateInput
from apps.inventory.models import Warehouse
from apps.trading.models import SaleLine

from .periods import daily_sales
from .reports import REPORTS

MAX_ROWS = 500
MAX_CHART_DAYS = 366


class ReportForm(PlainFieldsMixin, forms.Form):
    start = forms.DateField(label="From", widget=DateInput)
    end = forms.DateField(label="To", widget=DateInput)
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.all(), required=False, empty_label="All warehouses"
    )

    def __init__(self, data, *, report):
        today = timezone.localdate()
        self.defaults = {"start": today - timedelta(days=29), "end": today}
        super().__init__(data or self.defaults)
        if not report.has_dates:
            del self.fields["start"], self.fields["end"]
        if not report.has_warehouse:
            del self.fields["warehouse"]

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            raise forms.ValidationError("The first date has to come before the last one.")
        return data

    @property
    def values(self):
        """What the form says, or the last 30 days if it makes no sense."""
        return {**self.defaults, **(self.cleaned_data if self.is_valid() else {})}


class ReportAccess(PermissionRequiredMixin):
    permission_required = "accounts.view_reports"


    def get_reports(self):
        return [r for r in REPORTS.values() if r.allows(self.request.user)]


class ReportIndexPage(ReportAccess, TemplateView):
    template_name = "reports/index.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(reports=self.get_reports(), **kwargs)


class ReportPage(ReportAccess, TemplateView):
    template_name = "reports/report.html"

    def get(self, request, slug):
        self.report = REPORTS.get(slug)
        if not self.report:
            raise Http404
        if not self.report.allows(request.user):
            raise PermissionDenied
        filters = {
            name: request.GET[name]
            for name in ("start", "end", "warehouse")
            if name in request.GET
        }
        self.form = ReportForm(filters, report=self.report)
        self.values = self.form.values
        table = self.report.table(**self.values)
        if request.GET.get("format") == "xlsx":
            return workbook_response(self.report.title, table)
        return self.render_to_response(self.get_context_data(table=table))

    def get_context_data(self, table, **kwargs):
        count = len(table.rows)
        table.rows = table.rows[:MAX_ROWS]
        start, end = self.values["start"], self.values["end"]
        # One day is a single point, which the table already shows.
        chart = self.report.has_chart and 0 < (end - start).days < MAX_CHART_DAYS
        return super().get_context_data(
            report=self.report,
            reports=self.get_reports(),
            form=self.form,
            table=table,
            hidden=count - len(table.rows),
            series=daily_sales(SaleLine.objects.all(), start, end, profit=True)
            if chart and count
            else None,
            currency=Company.current().currency_symbol,
            **kwargs,
        )
