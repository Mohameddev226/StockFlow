from django.urls import path

from . import views

urlpatterns = [
    path("expenses/", views.ExpenseListPage.as_view(), name="expense_list"),
    path("expenses/add/", views.ExpenseAddPage.as_view(), name="expense_add"),
    path("expenses/<int:pk>/", views.ExpenseEditPage.as_view(), name="expense_edit"),
    path(
        "expenses/<int:pk>/delete/",
        views.ExpenseDeletePage.as_view(),
        name="expense_delete",
    ),
]
