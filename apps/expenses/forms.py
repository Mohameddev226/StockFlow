from django import forms
from django.utils import timezone

from apps.accounts.forms import PlainFieldsMixin
from apps.core.forms import DateFilterForm, DateInput

from .models import Expense


class ExpenseForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["category", "amount", "date", "description"]
        labels = {"description": "Description (optional)"}
        widgets = {"date": DateInput}
        error_messages = {"amount": {"min_value": "Enter an amount above zero."}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [
            ("", "Choose a category"),
            *Expense.Category.choices,
        ]
        self.fields["date"].widget.attrs["max"] = str(timezone.localdate())

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > timezone.localdate():
            raise forms.ValidationError(
                "This date is in the future. Record the expense when it is paid."
            )
        return date


class ExpenseFilterForm(DateFilterForm):
    category = forms.ChoiceField(
        choices=[("", "All categories"), *Expense.Category.choices], required=False
    )

    field_order = ["q", "category", "start", "end"]
