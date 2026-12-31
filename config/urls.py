from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("apps.public.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("", include("apps.inventory.urls")),
    path("", include("apps.trading.urls")),
    path("", include("apps.expenses.urls")),
    path("", include("apps.reports.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.company.urls")),
    path("admin/", admin.site.urls),
]
