from django import forms

from apps.core.forms import DateFilterForm, in_period
from apps.core.tables import Column
from apps.core.views import ListPage

from .models import AuditLog


class AuditFilterForm(DateFilterForm):
    action = forms.ChoiceField(required=False)

    field_order = ["q", "action", "start", "end"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        actions = AuditLog.objects.order_by("action").values_list("action", flat=True)
        self.fields["action"].choices = [("", "All actions")] + [
            (action, action.capitalize()) for action in actions.distinct()
        ]


class AuditListPage(ListPage):
    permission_required = "accounts.view_audit_logs"
    model = AuditLog
    title = "Audit logs"
    intro = "Who did what, and when. Entries can't be edited or deleted."
    filter_form = AuditFilterForm
    search_fields = ("user_name", "subject", "details")
    search_help = "Person, record or detail"
    paginate_by = 50
    export = True

    def apply_filters(self, rows, values):
        rows = in_period(rows, values)
        if action := values.get("action"):
            rows = rows.filter(action=action)
        return rows

    def get_columns(self):
        return [
            Column("When", "created_at", "datetime"),
            Column("Person", "user_name"),
            Column("Action", lambda entry: entry.action.capitalize()),
            Column("Record", "subject", sub="details", sub_label="Details"),
            Column("IP address", "ip_address"),
        ]
