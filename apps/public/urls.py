from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    # The same page for static/js/wake.js, because Netlify answers "/" itself.
    path("live/", views.home, name="home_live"),
    path("contact/", views.contact, name="contact"),
    path("terms/", views.terms, name="terms"),
]
