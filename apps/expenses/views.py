from django.db.models import Q
from django.urls import reverse

from apps.core.tables import Actions, Column
from apps.core.views import AddPage, DeletePage, EditPage, ListPage

from .forms import ExpenseFilterForm, ExpenseForm
from .models import Expense


class ExpenseMixin:
    permission_required = "accounts.manage_expenses"
    model = Expense
    noun = "expense"
    list_url = "expense_list"


class ExpenseListPage(ExpenseMixin, ListPage):
    title = "Expenses"
    intro = "What it costs to run the business. Net profit is what is left after these."
    empty = "No expenses yet. Add rent, salaries, electricity and other costs here."
    filter_form = ExpenseFilterForm
    search_help = "Category or description"
    export = True

    def get_rows(self):
        return Expense.objects.select_related("created_by")

    def apply_filters(self, rows, values):
        if category := values.get("category"):
            rows = rows.filter(category=category)
        if start := values.get("start"):
            rows = rows.filter(date__gte=start)
        if end := values.get("end"):
            rows = rows.filter(date__lte=end)
        return rows

    def search(self, rows, text):
        categories = [
            value
            for value, label in Expense.Category.choices
            if text.lower() in label.lower()
        ]
        return rows.filter(Q(description__icontains=text) | Q(category__in=categories))

    def get_totals(self, rows):
        return {"Amount": rows.total()}

    def get_buttons(self):
        return [("Add expense", reverse("expense_add"), "plus")]

    def get_columns(self):
        def edit(expense):
            return reverse("expense_edit", args=[expense.pk])

        return [
            Column("Category", "get_category_display", link=edit),
            Column("Date", "date", "date"),
            Column("Description", "description"),
            Column("Person", "created_by"),
            Column("Amount", "amount", "money"),
            Actions(lambda expense: ("Edit", edit(expense))),
        ]


class ExpenseAddPage(ExpenseMixin, AddPage):
    form_class = ExpenseForm
    extra_context = {
        "intro": "For running costs only. Goods you buy to sell belong under Purchases."
    }

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        return super().form_valid(form)


class ExpenseEditPage(ExpenseMixin, EditPage):
    form_class = ExpenseForm
    delete_url = "expense_delete"


class ExpenseDeletePage(ExpenseMixin, DeletePage):
    can_be_in_use = False
