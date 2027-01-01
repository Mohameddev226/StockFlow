import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse_lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name, default=""):
    return os.environ.get(name, default).strip()


def env_required(name):
    value = env(name)
    if not value:
        raise ImproperlyConfigured(f"Set {name} in the environment or in .env.")
    return value


def env_bool(name, default=False):
    value = env(name)
    return value.lower() in {"1", "true", "yes", "on"} if value else default


def env_list(name):
    return [item.strip() for item in env(name).split(",") if item.strip()]


# Core

SECRET_KEY = env_required("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG")
# The one address visitors use when Netlify stands in front of this server, and
# the secret both share. See config/middleware.py.
SITE_HOST = env("SITE_ADDRESS").split("//")[-1].strip("/")
PROXY_SECRET = env_required("PROXY_SECRET") if SITE_HOST else ""
# Render fills in RENDER_EXTERNAL_HOSTNAME itself.
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS") + list(
    filter(None, [SITE_HOST, env("RENDER_EXTERNAL_HOSTNAME")])
)
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "whitenoise.runserver_nostatic",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    # Listed after django.contrib.auth so that permissions exist before the
    # accounts app assigns them to role groups.
    "apps.accounts",
    "apps.audit",
    "apps.company",
    "apps.public",
    "apps.inventory",
    "apps.trading",
    "apps.expenses",
    "apps.reports",
    "apps.dashboard",
]

MIDDLEWARE = [
    "config.middleware.NetlifyMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every view needs a signed-in user unless it opts out with
    # @login_not_required, so new modules are protected by default.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.public.context_processors.site",
                "apps.dashboard.navigation.navigation",
            ],
        },
    },
]


# Data

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env_required("DB_NAME"),
        "USER": env_required("DB_USER"),
        "PASSWORD": env_required("DB_PASSWORD"),
        "HOST": env("DB_HOST", "127.0.0.1"),
        "PORT": env("DB_PORT", "5432"),
        # The development server uses a new thread for every browser connection,
        # so connections kept open there pile up until PostgreSQL refuses more.
        "CONN_MAX_AGE": 0 if DEBUG else 60,
        "CONN_HEALTH_CHECKS": True,
    }
}

# Rate limits are counted in the cache, so it has to be shared by all workers.
# The table is created by an accounts migration.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "stockflow_cache",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Authentication

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.AccountStatusBackend"]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# The first one is used for new passwords. The second reads those stored before
# it was added, which are converted when their owner signs in.
PASSWORD_HASHERS = [
    "apps.accounts.hashers.SmallServerArgon2Hasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LOGIN_URL = reverse_lazy("account_login")
LOGIN_REDIRECT_URL = reverse_lazy("dashboard")
LOGOUT_REDIRECT_URL = reverse_lazy("account_login")
PASSWORD_RESET_TIMEOUT = 60 * 60

ACCOUNT_ADAPTER = "apps.accounts.adapters.AccountAdapter"
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_USER_DISPLAY = str
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
# When False, only administrators can add people. Applies to Google as well.
ACCOUNT_SIGNUP_ENABLED = env_bool("REGISTRATION_OPEN", True)
# When False, every account can use the whole system, except user management.
# When True, each role only gets its own part. See apps/accounts/roles.py.
ROLE_LIMITS = env_bool("ROLE_LIMITS")
# New accounts can be used straight away, without confirming the email address.
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
# Stay silent when a password reset is requested for an unknown address.
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = False
ACCOUNT_RATE_LIMITS = {
    "login_failed": "20/m/ip,5/5m/key",
    "contact": "5/h/ip",
}
ACCOUNT_FORMS = {
    "login": "apps.accounts.forms.LoginForm",
    "signup": "apps.accounts.forms.SignupForm",
    "reset_password": "apps.accounts.forms.ForgotPasswordForm",
    "reset_password_from_key": "apps.accounts.forms.SetPasswordForm",
}

GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET")
GOOGLE_ENABLED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)

SOCIALACCOUNT_ADAPTER = "apps.accounts.adapters.SocialAccountAdapter"
SOCIALACCOUNT_EMAIL_VERIFICATION = "none"
# Matching an existing account by email alone is not enough to sign in to it.
# See SocialAccountAdapter.pre_social_login for the linking flow.
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["openid", "profile", "email"],
        "AUTH_PARAMS": {"access_type": "online", "prompt": "select_account"},
        "OAUTH_PKCE_ENABLED": True,
        "APPS": [
            {
                "client_id": GOOGLE_CLIENT_ID,
                "secret": GOOGLE_CLIENT_SECRET,
                "key": "",
            }
        ]
        if GOOGLE_ENABLED
        else [],
    }
}


# Email

EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "StockFlow <no-reply@localhost>")

# Without it, the "Forgot password" page sends people to their administrator.
EMAIL_ENABLED = bool(EMAIL_HOST) or DEBUG
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
elif DEBUG:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"


# Public site. Empty contact details are left off the page.

CONTACT_RECIPIENT_EMAIL = env("CONTACT_RECIPIENT_EMAIL")
CONTACT_PUBLIC_EMAIL = env("CONTACT_PUBLIC_EMAIL")
CONTACT_PUBLIC_PHONE = env("CONTACT_PUBLIC_PHONE")
CONTACT_PUBLIC_ADDRESS = env("CONTACT_PUBLIC_ADDRESS")


# Localisation

LANGUAGE_CODE = "en-us"
# Decides when a day starts and ends, so it affects daily sales figures.
TIME_ZONE = env("DJANGO_TIME_ZONE", "UTC")
# Used until an administrator saves another symbol on the settings page.
CURRENCY_SYMBOL = env("CURRENCY_SYMBOL", "$")
USE_I18N = True
USE_TZ = True


# Static files

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}


# Security

SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
# "Lax" is required: the Google callback is a cross-site navigation.
SESSION_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "3600"))

# Number of reverse proxies in front of Django. Leave at 0 when there are none:
# trusting forwarded headers without a proxy lets clients spoof them.
ALLAUTH_TRUSTED_PROXY_COUNT = int(env("DJANGO_PROXY_COUNT", "0"))
if ALLAUTH_TRUSTED_PROXY_COUNT:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
