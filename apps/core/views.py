"""Pages that every module shares: a list, a form and a delete confirmation."""

from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.http import HttpResponseRedirect
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.audit.models import describe_changes, record

from .excel import workbook_response
from .forms import FilterForm
from .tables import Table


class ListPage(PermissionRequiredMixin, ListView):
    """A searchable table with pages and an optional Excel download."""

    template_name = "core/list.html"
    paginate_by = 25
    title = ""
    intro = ""
    empty = "Nothing here yet."
    filter_form = FilterForm
    search_fields = ()
    search_help = ""
    export = False
    tabs = ()

    def get(self, request, *args, **kwargs):
        if self.export and request.GET.get("format") == "xlsx":
            rows = self.get_queryset()
            table = self.get_table(rows)
            table.totals = self.get_totals(rows)
            return workbook_response(self.title, table)
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        self.form = self.filter_form(self.request.GET or None)
        self.values = self.form.values if self.form.is_bound else {}
        rows = self.apply_filters(self.get_rows(), self.values)
        if text := self.values.get("q"):
            rows = self.search(rows, text)
        return rows

    def get_rows(self):
        return self.model.objects.all()

    def apply_filters(self, rows, values):
        return rows

    def search(self, rows, text):
        matches = Q()
        for name in self.search_fields:
            matches |= Q(**{f"{name}__icontains": text})
        # Lets "SAL-00012" and "12" find a document by its number.
        if hasattr(self.model, "key_from") and (key := self.model.key_from(text)):
            matches |= Q(pk=key)
        return rows.filter(matches)

    def get_columns(self):
        raise NotImplementedError

    def get_table(self, rows):
        return Table(self.get_columns(), rows)

    def get_totals(self, rows):
        """Totals by column label, for every row that matches the filters."""
        return {}

    def get_buttons(self):
        """(label, url, icon) for each button. The first one is highlighted."""
        return []

    def get_tabs(self):
        return self.tabs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        table = self.get_table(context["object_list"])
        table.totals = self.get_totals(self.object_list)
        if context["is_paginated"]:
            table.total_label = "Total of all pages"
        return {
            "title": self.title,
            "intro": self.intro,
            "empty": self.empty,
            "filters": self.form if self.filter_form else None,
            "filtered": bool(self.values),
            "search_help": self.search_help,
            "export": self.export,
            "buttons": self.get_buttons(),
            "tabs": self.get_tabs(),
            "table": table,
            **context,
        }


class RecordMixin(PermissionRequiredMixin):
    """Settings shared by the add, edit and delete pages of one kind of record."""

    noun = ""
    list_url = ""

    def get_success_url(self):
        return reverse(self.list_url)


class SaveMixin(RecordMixin):
    template_name = "core/form.html"
    delete_url = ""

    def form_valid(self, form):
        adding = form.instance.pk is None
        changes = "" if adding else describe_changes(form)
        with transaction.atomic():
            self.object = form.save()
            if adding or changes:
                record(
                    self.request, "added" if adding else "changed", self.object, changes
                )
        messages.success(
            self.request, f"{self.object} was {'added' if adding else 'updated'}."
        )
        return HttpResponseRedirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return {
            "title": f"{'Edit' if self.object else 'Add'} {self.noun}",
            "submit_label": "Save changes" if self.object else f"Add {self.noun}",
            "cancel_url": self.get_success_url(),
            "delete_url": reverse(self.delete_url, args=[self.object.pk])
            if self.object and self.delete_url
            else "",
            **context,
        }


class AddPage(SaveMixin, CreateView):
    pass


class EditPage(SaveMixin, UpdateView):
    pass


class DeletePage(RecordMixin, DeleteView):
    template_name = "core/confirm_delete.html"
    # Whether other records can point to this one, which then has to stay.
    can_be_in_use = True

    def form_valid(self, form):
        name = str(self.object)
        try:
            with transaction.atomic():
                record(self.request, "deleted", self.object)
                self.object.delete()
        except ProtectedError:
            messages.error(
                self.request, f"{name} is used by other records, so it can't be deleted."
            )
            return redirect(self.list_url)
        messages.success(self.request, f"{name} was deleted.")
        return redirect(self.list_url)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            noun=self.noun,
            can_be_in_use=self.can_be_in_use,
            cancel_url=self.get_success_url(),
            **kwargs,
        )
