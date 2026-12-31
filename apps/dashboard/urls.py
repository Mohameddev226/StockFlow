from django.urls import path

from apps.accounts.roles import Role

from .views import WorkspaceView, dashboard

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path(
        "admin/",
        WorkspaceView.as_view(role=Role.ADMINISTRATOR),
        name="dashboard_admin",
    ),
    path(
        "inventory/",
        WorkspaceView.as_view(role=Role.MANAGER),
        name="dashboard_inventory",
    ),
    path("sales/", WorkspaceView.as_view(role=Role.STAFF), name="dashboard_sales"),
]
