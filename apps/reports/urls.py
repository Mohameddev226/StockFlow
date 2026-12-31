from django.urls import path

from .views import ReportIndexPage, ReportPage

urlpatterns = [
    path("reports/", ReportIndexPage.as_view(), name="report_index"),
    path("reports/<slug:slug>/", ReportPage.as_view(), name="report"),
]
