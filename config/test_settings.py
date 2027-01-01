from .settings import *  # noqa: F403
from .settings import env

# Production hashing is slow by design, which only makes tests slow. The test
# that checks how passwords are stored switches the real hasher back on.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Tests must not depend on the details in a developer's own .env.
CONTACT_RECIPIENT_EMAIL = ""
CONTACT_PUBLIC_EMAIL = ""
CONTACT_PUBLIC_PHONE = ""
CONTACT_PUBLIC_ADDRESS = ""
CURRENCY_SYMBOL = "$"
ACCOUNT_SIGNUP_ENABLED = True
EMAIL_ENABLED = True
# Most tests check the limits. apps/core/test_open_access.py covers the rest.
ROLE_LIMITS = True
SITE_HOST = ""

# run_tests.py prepares one database that every module starts from.
if template := env("TEST_TEMPLATE"):
    DATABASES["default"]["TEST"] = {"TEMPLATE": template}  # noqa: F405
