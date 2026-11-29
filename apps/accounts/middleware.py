"""Keep the signed-in user's saved language in step with the language cookie."""

from __future__ import annotations

from django.conf import settings
from django.utils import translation

from .models import Profile


class ProfileLanguageMiddleware:
    """Apply ``Profile.language`` after login and after profile edits.

    LocaleMiddleware reads the language cookie before AuthenticationMiddleware
    has a user. This small middleware fills the gap: when a signed-in farmer's
    saved language differs from the cookie, it activates that language and
    writes the cookie on the response. The language switcher updates the
    profile itself, so there is no loop.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        desired = None
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            profile = Profile.objects.filter(user_id=user.pk).only("language").first()
            if profile and request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME) != profile.language:
                desired = profile.language
                translation.activate(desired)
                request.LANGUAGE_CODE = desired

        response = self.get_response(request)
        if desired and settings.LANGUAGE_COOKIE_NAME not in response.cookies:
            response.set_cookie(
                settings.LANGUAGE_COOKIE_NAME,
                desired,
                max_age=settings.LANGUAGE_COOKIE_AGE,
                path=settings.LANGUAGE_COOKIE_PATH,
                domain=settings.LANGUAGE_COOKIE_DOMAIN,
                secure=settings.LANGUAGE_COOKIE_SECURE,
                httponly=settings.LANGUAGE_COOKIE_HTTPONLY,
                samesite=settings.LANGUAGE_COOKIE_SAMESITE,
            )
        return response
