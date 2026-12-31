from django.urls import path

from .views import SettingsPage

urlpatterns = [path("settings/", SettingsPage.as_view(), name="settings")]
