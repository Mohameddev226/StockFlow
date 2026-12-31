from django.conf import settings


def site(request):
    return {
        "google_enabled": settings.GOOGLE_ENABLED,
        "registration_open": settings.ACCOUNT_SIGNUP_ENABLED,
        "email_enabled": settings.EMAIL_ENABLED,
        "show_setup_hints": settings.DEBUG,
        "contact_details": {
            "email": settings.CONTACT_PUBLIC_EMAIL,
            "phone": settings.CONTACT_PUBLIC_PHONE,
            "address": settings.CONTACT_PUBLIC_ADDRESS,
        },
    }
