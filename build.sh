#!/bin/sh
# Render runs this before every start of a new version.
set -e
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py first_admin
