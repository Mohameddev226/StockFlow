from importlib import import_module

from django.apps import apps
from django.db import connection
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import Role

from .utils import AccountTestCase, make_admin, make_user


class UserAccessTests(AccountTestCase):
    def setUp(self):
        self.admin = make_admin()
        self.client.force_login(self.admin)

    def review(self, user, action, **data):
        response = self.client.post(
            reverse("user_review", args=[user.pk]), {"action": action, **data}, follow=True
        )
        user.refresh_from_db()
        return response

    def test_list_shows_name_email_and_phone(self):
        make_user("new@example.com", full_name="New Hire", phone="+1 555 010 0199")
        make_user("old@example.com", full_name="Old Hand", status="suspended")
        response = self.client.get(reverse("user_access"))
        for text in ("New Hire", "new@example.com", "+1 555 010 0199"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Old Hand")
        response = self.client.get(reverse("user_access"), {"status": "suspended"})
        self.assertContains(response, "Old Hand")

    def test_unknown_status_falls_back_to_active_accounts(self):
        for status in ("pending", "nonsense"):
            response = self.client.get(reverse("user_access"), {"status": status})
            self.assertContains(response, "Ada Admin")

    def test_suspension_ends_open_sessions(self):
        user = make_user()
        user_client = self.client_class()
        user_client.force_login(user)
        self.assertEqual(user_client.get("/dashboard/sales/").status_code, 200)
        self.review(user, "suspend")
        self.assertRedirects(
            user_client.get("/dashboard/sales/"),
            reverse("account_login") + "?next=/dashboard/sales/",
        )
        self.review(user, "reactivate")
        self.assertEqual(user.status, "active")

    def test_role_change_moves_the_user_between_groups(self):
        user = make_user()
        self.review(user, "change_role", role=Role.MANAGER)
        self.assertEqual([g.name for g in user.groups.all()], [Role.MANAGER.label])

    def test_actions_must_fit_the_current_status(self):
        user = make_user(status="suspended")
        response = self.review(user, "change_role", role=Role.MANAGER)
        self.assertContains(response, "no longer applies")
        for action in ("approve", "make_superuser", ""):
            self.assertContains(self.review(user, action), "Choose a valid action")
        self.assertEqual((user.status, user.role), ("suspended", Role.STAFF))

    def test_admins_cannot_change_themselves_or_a_superuser(self):
        self.review(self.admin, "suspend")
        self.assertEqual(self.admin.status, "active")
        root = User.objects.create_superuser("root@example.com", "x", full_name="Root")
        self.review(root, "suspend")
        self.assertEqual(root.status, "active")

    def test_other_roles_and_visitors_are_refused(self):
        target = make_user("target@example.com")
        urls = [
            ("get", reverse("user_access")),
            ("post", reverse("user_review", args=[target.pk])),
        ]
        for role in (Role.STAFF, Role.MANAGER):
            self.client.force_login(make_user(f"{role}@example.com", role=role))
            for method, url in urls:
                response = getattr(self.client, method)(url, {"action": "suspend"})
                self.assertEqual(response.status_code, 403)
        self.client.logout()
        for method, url in urls:
            response = getattr(self.client, method)(url)
            self.assertRedirects(response, f"{reverse('account_login')}?next={url}")
        target.refresh_from_db()
        self.assertEqual(target.status, "active")


class RemoveApprovalMigrationTests(AccountTestCase):
    def test_waiting_accounts_become_usable_and_refused_ones_stay_out(self):
        for status in ("pending", "approved", "rejected", "suspended"):
            make_user(f"{status}@example.com", status=status)
        migration = import_module("apps.accounts.migrations.0003_remove_approval")
        with connection.schema_editor() as schema_editor:
            migration.convert_statuses(apps, schema_editor)
        self.assertEqual(
            dict(User.objects.values_list("email", "status")),
            {
                "pending@example.com": "active",
                "approved@example.com": "active",
                "rejected@example.com": "suspended",
                "suspended@example.com": "suspended",
            },
        )
        self.assertRedirects(
            self.sign_in("pending@example.com"), "/dashboard/", target_status_code=302
        )
