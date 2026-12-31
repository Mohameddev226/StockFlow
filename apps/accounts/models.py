from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from .roles import PERMISSIONS, Role


class UserManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, email):
        return self.get(email=email.lower())

    def create_user(self, email, password=None, **fields):
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email, **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **fields):
        fields.update(
            is_staff=True,
            is_superuser=True,
            role=Role.ADMINISTRATOR,
            status=User.Status.ACTIVE,
        )
        return self.create_user(email, password, **fields)


class User(AbstractBaseUser, PermissionsMixin):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    email = models.EmailField("email address", unique=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(
        "phone number",
        max_length=24,
        blank=True,
        validators=[
            RegexValidator(
                r"^\+?(?:[ ()./-]*\d){7,15}[ ]*$",
                "Enter a valid phone number, for example +1 555 010 0199.",
            )
        ],
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STAFF)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
        help_text="Suspended accounts cannot sign in.",
    )
    is_active = models.BooleanField("active", default=True)
    is_staff = models.BooleanField(
        "Django admin access",
        default=False,
        help_text="Allows signing in to the /admin/ site.",
    )
    date_joined = models.DateTimeField("registered", default=timezone.now)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["-date_joined"]
        permissions = list(PERMISSIONS.items())

    def __str__(self):
        return self.full_name or self.email

    def save(self, *args, **kwargs):
        # Sign-in looks addresses up in lower case, and "A@x.com" and "a@x.com"
        # must never become two accounts.
        self.email = self.email.lower()
        super().save(*args, **kwargs)

    def get_full_name(self):
        return self.full_name

    def get_short_name(self):
        return self.full_name.split(" ")[0]

    @property
    def initials(self):
        words = self.full_name.split() or [self.email]
        return "".join(word[0] for word in (words[0], *words[1:][-1:])).upper()

    @property
    def access_block(self):
        """Why this account may not sign in, or None when it may."""
        if self.status == self.Status.SUSPENDED:
            return "suspended"
        if not self.is_active:
            return "inactive"
        return None


class InvalidTransition(Exception):
    """The account is no longer in a state that allows this action."""


# action: (status it applies to, resulting status)
REVIEW_ACTIONS = {
    "suspend": (User.Status.ACTIVE, User.Status.SUSPENDED),
    "reactivate": (User.Status.SUSPENDED, User.Status.ACTIVE),
    "change_role": (User.Status.ACTIVE, User.Status.ACTIVE),
}


def review_account(user, *, action, reviewer, role=None):
    """Apply an administrator's decision to an account."""
    required_status, new_status = REVIEW_ACTIONS[action]
    if user.status != required_status:
        raise InvalidTransition(
            f"{user} is {user.get_status_display().lower()}, "
            "so that action no longer applies."
        )
    user.status = new_status
    if action == "reactivate":
        user.is_active = True
    if role and action == "change_role":
        user.role = role
    user.reviewed_by = reviewer
    user.reviewed_at = timezone.now()
    user.save()
