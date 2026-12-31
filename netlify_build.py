"""Netlify's build step: collect the design files and fill in Render's address."""

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
PLACEHOLDER = "RENDER_URL_PLACEHOLDER"


def main():
    server = urlsplit(os.environ.get("RENDER_URL", "").strip())
    if server.scheme != "https" or not server.netloc:
        sys.exit("Set RENDER_URL to Render's address, https://NAME.onrender.com")
    if not os.environ.get("PROXY_SECRET"):
        sys.exit("Set PROXY_SECRET to the value it has on Render.")

    # Collecting files needs Django's settings, but not a database.
    for name in ("DJANGO_SECRET_KEY", "DB_NAME", "DB_USER", "DB_PASSWORD"):
        os.environ[name] = "not-used-on-netlify"
    os.environ["DJANGO_DEBUG"] = "False"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    import django
    from django.conf import settings
    from django.core.management import call_command

    django.setup()
    settings.STATIC_ROOT = HERE / "netlify-site" / "static"
    call_command("collectstatic", interactive=False, clear=True)

    config = HERE / "netlify.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace(f'"{PLACEHOLDER}/', f'"https://{server.netloc}/'),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
