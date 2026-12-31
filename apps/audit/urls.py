from django.urls import path

from .views import AuditListPage

urlpatterns = [path("audit-logs/", AuditListPage.as_view(), name="audit_list")]
