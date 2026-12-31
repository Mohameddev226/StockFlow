from allauth.socialaccount.models import SocialApp, SocialToken
from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserCreationForm

from .models import User

# Google credentials come from the environment, and tokens are not stored.
admin.site.unregister([SocialApp, SocialToken])
admin.site.site_header = "StockFlow administration"
admin.site.site_title = "StockFlow"


class AddUserForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["email", "full_name"]
        field_classes = {"email": forms.EmailField}


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    add_form = AddUserForm
    ordering = ["-date_joined"]
    list_display = ["full_name", "email", "phone", "role", "status", "date_joined"]
    list_filter = ["status", "role", "is_active"]
    search_fields = ["full_name", "email", "phone"]
    readonly_fields = [
        "date_joined",
        "last_login",
        "terms_accepted_at",
        "reviewed_by",
        "reviewed_at",
    ]
    # Groups follow from the role (see signals.py), so they are not editable.
    filter_horizontal = ["user_permissions"]
    fieldsets = [
        (None, {"fields": ["email", "password", "full_name", "phone"]}),
        ("Access", {"fields": ["status", "role", "is_active", "is_staff", "is_superuser"]}),
        ("Extra permissions", {"classes": ["collapse"], "fields": ["user_permissions"]}),
        ("History", {"fields": readonly_fields}),
    ]
    add_fieldsets = [
        (
            None,
            {
                "classes": ["wide"],
                "fields": [
                    "email",
                    "full_name",
                    "phone",
                    "role",
                    "status",
                    "password1",
                    "password2",
                ],
            },
        ),
    ]
