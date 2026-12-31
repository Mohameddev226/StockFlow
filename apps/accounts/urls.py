"""Account routes.

Only the allauth views StockFlow uses are exposed, rather than including
``allauth.urls`` wholesale. The route names are the ones allauth looks up.
"""

from allauth.account import views as account
from allauth.socialaccount.providers.google import views as google
from django.urls import path, re_path

from . import views

urlpatterns = [
    path(
        "login/",
        account.LoginView.as_view(template_name="accounts/login.html"),
        name="account_login",
    ),
    path(
        "signup/",
        account.SignupView.as_view(template_name="accounts/signup.html"),
        name="account_signup",
    ),
    path(
        "logout/",
        account.LogoutView.as_view(template_name="accounts/logout.html"),
        name="account_logout",
    ),
    path("status/", views.access_blocked, name="account_inactive"),
    # Password recovery
    path(
        "password/reset/",
        views.ForgotPasswordView.as_view(),
        name="account_reset_password",
    ),
    path(
        "password/reset/sent/",
        account.PasswordResetDoneView.as_view(
            template_name="accounts/password_reset_sent.html"
        ),
        name="account_reset_password_done",
    ),
    path(
        "password/reset/complete/",
        account.PasswordResetFromKeyDoneView.as_view(
            template_name="accounts/password_reset_complete.html"
        ),
        name="account_reset_password_from_key_done",
    ),
    re_path(
        r"^password/reset/key/(?P<uidb36>[0-9A-Za-z]+)-(?P<key>.+)/$",
        account.PasswordResetFromKeyView.as_view(
            template_name="accounts/password_reset.html"
        ),
        name="account_reset_password_from_key",
    ),
    # Google
    path("google/login/", google.oauth2_login, name="google_login"),
    path("google/login/callback/", google.oauth2_callback, name="google_callback"),
    path("google/link/", views.LinkGoogleView.as_view(), name="account_link_google"),
    # Administration
    path("users/", views.UserListView.as_view(), name="user_access"),
    path("users/add/", views.UserAddPage.as_view(), name="user_add"),
    path("users/<int:pk>/review/", views.UserReviewView.as_view(), name="user_review"),
]
