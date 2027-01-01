from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import Role

from .utils import PASSWORD, AccountTestCase, lift_role_limits, make_admin, make_user


class SignupTests(AccountTestCase):
    url = "/accounts/signup/"

    def register(self, **overrides):
        data = {
            "full_name": "Amina Yusuf",
            "email": "amina@example.com",
            "phone": "+254 700 000 000",
            "password1": PASSWORD,
            "password2": PASSWORD,
            "terms": "on",
            **overrides,
        }
        return self.client.post(self.url, data)

    def test_registration_signs_the_new_user_in(self):
        response = self.register()
        self.assertRedirects(response, "/dashboard/", target_status_code=302)
        user = User.objects.get(email="amina@example.com")
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        workspace = self.client.get("/dashboard/", follow=True)
        self.assertEqual(workspace.redirect_chain[-1][0], "/dashboard/sales/")
        self.assertContains(workspace, "Welcome, Amina")

        self.client.post(reverse("account_logout"))
        self.assertSignedOut()
        self.assertRedirects(
            self.sign_in("amina@example.com"), "/dashboard/", target_status_code=302
        )

    def test_registration_creates_an_active_staff_account(self):
        self.register()
        user = User.objects.get(email="amina@example.com")
        self.assertEqual((user.role, user.status), (Role.STAFF, "active"))
        self.assertTrue(user.check_password(PASSWORD))
        self.assertNotIn(PASSWORD, user.password)
        self.assertEqual(user.full_name, "Amina Yusuf")
        self.assertEqual(user.phone, "+254 700 000 000")
        self.assertIsNotNone(user.terms_accepted_at)
        self.assertEqual([g.name for g in user.groups.all()], [Role.STAFF.label])

    def test_new_users_cannot_reach_administrator_pages(self):
        self.register()
        user = User.objects.get(email="amina@example.com")
        for url in ("/accounts/users/", "/dashboard/admin/", "/dashboard/inventory/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        response = self.client.post(
            reverse("user_review", args=[user.pk]),
            {"action": "change_role", "role": "administrator"},
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.get("/admin/")
        self.assertRedirects(response, "/admin/login/?next=/admin/")
        user.refresh_from_db()
        self.assertEqual(user.role, Role.STAFF)

    def test_without_limits_new_users_get_the_whole_system(self):
        lift_role_limits()
        owner = make_admin()
        self.register()
        user = User.objects.get(email="amina@example.com")
        page = self.client.get("/dashboard/", follow=True)
        for label in ("Add Product", "Warehouses", "Purchases", "Expenses", "Settings"):
            self.assertContains(page, label)
        self.assertNotContains(page, "User Management")
        # They still can't make themselves an administrator or shut out the owner.
        for account, data in (
            (user, {"action": "change_role", "role": "administrator"}),
            (owner, {"action": "suspend"}),
        ):
            url = reverse("user_review", args=[account.pk])
            self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.client.get("/accounts/users/").status_code, 403)
        self.assertRedirects(self.client.get("/admin/"), "/admin/login/?next=/admin/")
        user.refresh_from_db()
        owner.refresh_from_db()
        self.assertEqual((user.role, user.is_staff), (Role.STAFF, False))
        self.assertEqual(owner.status, "active")

    def test_a_refused_registration_signs_nobody_in(self):
        make_user("amina@example.com")
        self.register()
        self.assertSignedOut()

    def test_submitted_privileges_are_ignored(self):
        self.register(
            role="administrator",
            is_staff="on",
            is_superuser="on",
            is_active="on",
        )
        user = User.objects.get(email="amina@example.com")
        self.assertEqual(user.role, Role.STAFF)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.has_perm("accounts.manage_employees"))

    def test_duplicate_email_is_refused(self):
        make_user("amina@example.com")
        response = self.register(email="AMINA@example.com")
        self.assertContains(response, "An account with this email address already exists.")
        self.assertEqual(User.objects.count(), 1)

    def test_empty_form_lists_every_required_field(self):
        response = self.client.post(self.url, {})
        self.assertEqual(
            set(response.context["form"].errors),
            {"full_name", "email", "phone", "password1", "password2", "terms"},
        )

    def test_invalid_values_are_refused(self):
        cases = {
            "password2": {"password2": "Different-horse-42"},
            "phone": {"phone": "call me"},
            "email": {"email": "not-an-email"},
            "terms": {"terms": ""},
        }
        for field, change in cases.items():
            with self.subTest(field):
                self.assertIn(field, self.register(**change).context["form"].errors)
        for weak in ("Short-1", "password123", "839201746512", "amina@example"):
            with self.subTest(weak):
                response = self.register(password1=weak, password2=weak)
                self.assertIn("password1", response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    @override_settings(ACCOUNT_SIGNUP_ENABLED=False)
    def test_closed_registration_accepts_nobody(self):
        for response in (self.client.get(self.url), self.register()):
            self.assertContains(response, "Registration is closed")
        self.assertFalse(User.objects.exists())
        for url in ("/", "/accounts/login/"):
            response = self.client.get(url)
            self.assertNotContains(response, self.url)
            self.assertContains(response, "/accounts/login/")

    @override_settings(ACCOUNT_SIGNUP_ENABLED=False)
    def test_administrators_can_add_people_while_registration_is_closed(self):
        make_admin()
        self.sign_in("admin@example.com")
        self.client.post(
            reverse("user_add"),
            {
                "full_name": "Amina Yusuf",
                "email": "amina@example.com",
                "role": Role.STAFF,
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.client.post(reverse("account_logout"))
        self.sign_in("amina@example.com")
        self.assertEqual(self.client.get("/dashboard/sales/").status_code, 200)
