from allauth.account import forms as allauth_forms
from django import forms
from django.contrib.auth.forms import BaseUserCreationForm

from .models import User
from .roles import Role

PASSWORD_HELP = (
    "Use at least 10 characters. Avoid common passwords and your name or email."
)


class PlainFieldsMixin:
    """Bootstrap inputs with visible labels in place of placeholder text."""

    labels = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.label = self.labels.get(name, field.label)
            attrs = field.widget.attrs
            attrs.pop("placeholder", None)
            if isinstance(field.widget, forms.CheckboxInput):
                attrs["class"] = "form-check-input"
            elif isinstance(field.widget, forms.Select):
                attrs["class"] = "form-select"
            else:
                attrs["class"] = "form-control"


class LoginForm(PlainFieldsMixin, allauth_forms.LoginForm):
    labels = {
        "login": "Email address",
        "password": "Password",
        "remember": "Remember me",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"].help_text = ""


class SignupForm(PlainFieldsMixin, allauth_forms.SignupForm):
    full_name = forms.CharField(
        max_length=150,
        strip=True,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    phone = forms.CharField(
        max_length=24,
        validators=User._meta.get_field("phone").validators,
        widget=forms.TextInput(
            attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}
        ),
    )
    terms = forms.BooleanField(
        error_messages={"required": "Accept the terms and conditions to continue."}
    )

    field_order = ["full_name", "email", "phone", "password1", "password2", "terms"]
    labels = {
        "full_name": "Full name",
        "email": "Email address",
        "phone": "Phone number",
        "password1": "Password",
        "password2": "Confirm password",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = PASSWORD_HELP


class ForgotPasswordForm(PlainFieldsMixin, allauth_forms.ResetPasswordForm):
    labels = {"email": "Email address"}


class SetPasswordForm(PlainFieldsMixin, allauth_forms.ResetPasswordKeyForm):
    labels = {"password1": "New password", "password2": "Confirm new password"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].help_text = PASSWORD_HELP


class LinkGoogleForm(PlainFieldsMixin, forms.Form):
    password = forms.CharField(
        label="StockFlow password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class AddUserForm(PlainFieldsMixin, BaseUserCreationForm):
    """An account made by an administrator, who may choose any role."""

    labels = {"password1": "Password", "password2": "Confirm password"}

    class Meta:
        model = User
        fields = ["full_name", "email", "phone", "role"]
        field_classes = {"email": forms.EmailField}
        labels = {
            "full_name": "Full name",
            "email": "Email address",
            "phone": "Phone number (optional)",
        }
        error_messages = {
            "email": {"unique": "An account with this email address already exists."}
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Django puts the cursor in the email field, which comes second here.
        self.fields["email"].widget.attrs.pop("autofocus", None)
        self.fields["password1"].help_text = PASSWORD_HELP
        self.fields["password2"].help_text = ""

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class ReviewForm(forms.Form):
    action = forms.ChoiceField(
        choices=[
            (action, action)
            for action in ("suspend", "reactivate", "change_role")
        ]
    )
    role = forms.ChoiceField(choices=Role.choices, required=False)

    def clean(self):
        data = super().clean()
        if data.get("action") == "change_role" and not data.get("role"):
            self.add_error("role", "Choose a role.")
        return data
