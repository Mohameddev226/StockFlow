from django import forms

from apps.accounts.forms import PlainFieldsMixin


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class FilterForm(PlainFieldsMixin, forms.Form):
    """Filters above a list. A value that makes no sense is simply not applied."""

    q = forms.CharField(label="Search", max_length=100, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["q"].widget.attrs["type"] = "search"

    @property
    def values(self):
        self.is_valid()
        return {name: value for name, value in self.cleaned_data.items() if value}


class DateFilterForm(FilterForm):
    start = forms.DateField(label="From", required=False, widget=DateInput)
    end = forms.DateField(label="To", required=False, widget=DateInput)


def in_period(queryset, values, field="created_at"):
    if start := values.get("start"):
        queryset = queryset.filter(**{f"{field}__date__gte": start})
    if end := values.get("end"):
        queryset = queryset.filter(**{f"{field}__date__lte": end})
    return queryset
