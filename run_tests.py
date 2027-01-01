"""Run the test modules side by side, each on its own test database."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

# The slowest ones come first, so that nothing is left waiting at the end.
MODULES = [
    "apps.core.test_open_access",
    "apps.core.tests",
    "apps.inventory.test_transactions",
    "apps.trading",
    "apps.inventory.tests",
    "apps.accounts.tests.test_login",
    "apps.dashboard",
    "apps.accounts.tests.test_google",
    "apps.accounts.tests.test_user_access",
    "apps.accounts.tests.test_signup",
    "apps.accounts.tests.test_password_reset",
    "apps.accounts.tests.test_first_admin",
    "apps.audit",
    "apps.reports",
    "apps.expenses",
    "apps.public",
    "apps.company",
]
TEMPLATE = "stockflow_template"

os.environ["DJANGO_SETTINGS_MODULE"] = "config.test_settings"


def run(module):
    return subprocess.run(
        [sys.executable, "manage.py", "test", module, "--noinput"],
        env={
            **os.environ,
            "DB_NAME": "stockflow_" + module.replace(".", "_"),
            "TEST_TEMPLATE": f"test_{TEMPLATE}",
        },
        capture_output=True,
        text=True,
    )


def main():
    os.environ["DB_NAME"] = TEMPLATE
    import django
    from django.db import connection

    django.setup()
    # Building the tables takes longer than most tests, so it happens once.
    # PostgreSQL then copies the finished database for each module.
    connection.creation.create_test_db(verbosity=0, autoclobber=True, serialize=False)
    connection.close()

    failed = False
    try:
        with ThreadPoolExecutor(max_workers=min(len(MODULES), os.cpu_count() or 1)) as pool:
            for module, result in zip(MODULES, pool.map(run, MODULES)):
                if result.returncode:
                    failed = True
                    print(f"FAIL  {module}\n{result.stdout}{result.stderr}")
                else:
                    lines = result.stderr.splitlines()
                    ran = next(line for line in lines if line.startswith("Ran "))
                    print(f"ok    {module}: {ran}")
    finally:
        connection.creation.destroy_test_db(TEMPLATE, verbosity=0)
    sys.exit(failed)


if __name__ == "__main__":
    main()
