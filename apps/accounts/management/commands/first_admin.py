import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User


class Command(BaseCommand):
    help = (
        "Create the first administrator from ADMIN_EMAIL and ADMIN_PASSWORD, for "
        "servers without a terminal. Does nothing once there is an administrator."
    )

    def handle(self, **options):
        if User.objects.filter(is_superuser=True).exists():
            self.stdout.write("There is an administrator already.")
            return
        email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("ADMIN_PASSWORD", "")
        if not (email and password):
            raise CommandError("Set ADMIN_EMAIL and ADMIN_PASSWORD.")

        user = User(email=email, full_name="Administrator")
        try:
            user.clean_fields(exclude=["password"])
            user.validate_unique()
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from None
        User.objects.create_superuser(email, password, full_name=user.full_name)
        self.stdout.write("The first administrator was created.")
