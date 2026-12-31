from allauth.account.adapter import get_adapter
from allauth.account.utils import perform_login
from allauth.account.views import PasswordResetView
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import FormView, ListView

from apps.audit.models import record
from apps.core.views import AddPage

from .adapters import ACCESS_BLOCK_SESSION_KEY, GOOGLE_LINK_SESSION_KEY
from .forms import AddUserForm, LinkGoogleForm, ReviewForm
from .models import InvalidTransition, User, review_account
from .roles import Role


@login_not_required
@never_cache
def access_blocked(request):
    """Explain a refused sign-in. Only reachable after proving the password."""
    reason = request.session.get(ACCESS_BLOCK_SESSION_KEY)
    if not reason:
        return redirect("account_login")
    return render(request, "accounts/account_blocked.html", {"reason": reason})


class ForgotPasswordView(PasswordResetView):
    template_name = "accounts/forgot_password.html"

    def post(self, request, *args, **kwargs):
        if not settings.EMAIL_ENABLED:
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)


@method_decorator([login_not_required, never_cache], name="dispatch")
class LinkGoogleView(FormView):
    """Link a verified Google identity to the account that owns the address."""

    form_class = LinkGoogleForm
    template_name = "accounts/link_google.html"

    def dispatch(self, request, *args, **kwargs):
        try:
            self.sociallogin = SocialLogin.deserialize(
                request.session.get(GOOGLE_LINK_SESSION_KEY)
            )
        except ValueError:
            return redirect("account_login")
        self.email = self.sociallogin.user.email
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(email=self.email, **kwargs)

    def form_valid(self, form):
        # The adapter applies the same failed-attempt limits as the login form.
        adapter = get_adapter(self.request)
        try:
            user = adapter.authenticate(
                self.request, email=self.email, password=form.cleaned_data["password"]
            )
            if user is None:
                raise ValidationError("Incorrect password.")
        except ValidationError as error:
            form.add_error("password", error)
            return self.form_invalid(form)

        del self.request.session[GOOGLE_LINK_SESSION_KEY]
        self.sociallogin.connect(self.request, user)
        return perform_login(
            self.request,
            user,
            email_verification="none",
            redirect_url=self.sociallogin.get_redirect_url(self.request),
            signal_kwargs={"sociallogin": self.sociallogin},
        )


class UserAccessMixin(PermissionRequiredMixin):
    permission_required = "accounts.manage_employees"


class UserListView(UserAccessMixin, ListView):
    template_name = "accounts/user_list.html"
    context_object_name = "accounts"
    paginate_by = 25

    def get_queryset(self):
        requested = self.request.GET.get("status")
        self.status = User.Status(
            requested if requested in User.Status.values else User.Status.ACTIVE
        )
        self.query = self.request.GET.get("q", "").strip().replace("\x00", "")
        google = SocialAccount.objects.filter(user=OuterRef("pk"), provider="google")
        return (
            User.objects.filter(status=self.status)
            .filter(Q(full_name__icontains=self.query) | Q(email__icontains=self.query))
            .annotate(uses_google=Exists(google))
        )

    def get_context_data(self, **kwargs):
        counts = dict(
            User.objects.order_by().values_list("status").annotate(Count("pk"))
        )
        return super().get_context_data(
            status=self.status,
            user_query=self.query,
            tabs=[(status, counts.get(status, 0)) for status in User.Status],
            roles=Role.choices,
            **kwargs,
        )


class UserAddPage(UserAccessMixin, AddPage):
    model = User
    form_class = AddUserForm
    noun = "user"
    list_url = "user_access"


class UserReviewView(UserAccessMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        form = ReviewForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Choose a valid action and role.")
            return self._back()

        action = form.cleaned_data["action"]
        with transaction.atomic():
            account = get_object_or_404(User.objects.select_for_update(), pk=pk)
            if account == request.user:
                messages.error(request, "You cannot change your own access.")
                return self._back()
            if account.is_superuser and not request.user.is_superuser:
                messages.error(request, "Only a superuser can change that account.")
                return self._back()
            before = account.get_role_display()
            try:
                review_account(
                    account,
                    action=action,
                    role=form.cleaned_data["role"],
                    reviewer=request.user,
                )
            except InvalidTransition as error:
                messages.error(request, str(error))
                return self._back()

            if action == "change_role":
                details = f"Role: {before} to {account.get_role_display()}"
                record(request, "changed", account, details)
            else:
                word = {"suspend": "suspended", "reactivate": "reactivated"}[action]
                record(request, word, account)

        outcome = {
            "suspend": f"{account} was suspended and signed out.",
            "reactivate": f"{account} can sign in again.",
            "change_role": f"{account} is now {account.get_role_display()}.",
        }[action]
        messages.success(request, outcome)
        return self._back()

    def _back(self):
        status = self.request.POST.get("return_status", "")
        query = f"?status={status}" if status in User.Status.values else ""
        return HttpResponseRedirect(reverse("user_access") + query)
