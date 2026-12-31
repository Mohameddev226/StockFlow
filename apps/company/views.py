from django import forms

from apps.accounts.forms import PlainFieldsMixin
from apps.core.views import EditPage

from .models import Company


class CompanyForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Company
        fields = ["name", "address", "phone", "email", "currency_symbol", "invoice_note"]


class SettingsPage(EditPage):
    permission_required = "accounts.manage_system_settings"
    form_class = CompanyForm
    list_url = "settings"
    extra_context = {
        "title": "Settings",
        "intro": "These details appear on invoices and receipts.",
        "cancel_url": "",
    }

    def get_object(self):
        company = Company.current()
        company.pk = 1
        return company
