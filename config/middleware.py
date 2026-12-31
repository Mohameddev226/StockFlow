import jwt
from django.conf import settings
from django.core.exceptions import MiddlewareNotUsed
from django.http import HttpResponse, HttpResponseRedirect


class NetlifyMiddleware:
    """Serve the site at its Netlify address, and only there.

    Netlify passes requests on under this server's own host name. Links, the
    Google callback and the CSRF check need the address in the visitor's
    browser, so it is put back here. Netlify signs what it passes on. Without
    that check, anyone could call this server directly and make up an IP address.
    """

    def __init__(self, get_response):
        if not settings.SITE_HOST:
            raise MiddlewareNotUsed
        self.get_response = get_response

    def __call__(self, request):
        # Read from META: request.headers would remember the values changed below.
        if not any(name.startswith("HTTP_X_NF_") for name in request.META):
            # Someone opened this server's own address, or it is a health check.
            return HttpResponseRedirect(
                f"https://{settings.SITE_HOST}{request.get_full_path()}"
            )
        try:
            jwt.decode(
                request.META.get("HTTP_X_NF_SIGN", ""),
                settings.PROXY_SECRET,
                algorithms=["HS256"],
                issuer="netlify",
                leeway=30,
                options={"require": ["exp"]},
            )
        except jwt.InvalidTokenError:
            return HttpResponse(
                "PROXY_SECRET on Netlify is missing or differs from this server's.",
                content_type="text/plain",
                status=403,
            )
        request.META["HTTP_HOST"] = settings.SITE_HOST
        request.META["HTTP_X_FORWARDED_FOR"] = request.META.get(
            "HTTP_X_NF_CLIENT_CONNECTION_IP", ""
        )
        response = self.get_response(request)
        # Pages hold private data, so Netlify must never keep a copy.
        response.headers.setdefault("Cache-Control", "private")
        return response
