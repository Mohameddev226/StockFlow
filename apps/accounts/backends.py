from allauth.account.auth_backends import AuthenticationBackend


class AccountStatusBackend(AuthenticationBackend):
    """Email and password sign-in for accounts that are not suspended.

    Django calls user_can_authenticate() on sign-in and again whenever it loads
    the user of a session, so suspending an account also ends its open sessions.
    """

    def user_can_authenticate(self, user):
        return user.access_block is None
