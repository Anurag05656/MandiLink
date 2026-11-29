"""Thin account views: parse input, call services, pick a template."""

from __future__ import annotations

import logging
from smtplib import SMTPException

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordChangeView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.translation import check_for_language
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.decorators.http import require_GET
from django.views.i18n import set_language as django_set_language

from apps.marketplace import selectors as marketplace_selectors
from apps.marketplace import services as marketplace_services
from apps.prices.selectors import distinct_states, districts_for

from . import services, throttles
from .forms import (
    EmailAuthenticationForm,
    ProfileForm,
    SignupForm,
    StyledPasswordChangeForm,
    StyledPasswordResetForm,
    StyledSetPasswordForm,
)
from .models import Profile

logger = logging.getLogger(__name__)

LOGIN_THROTTLE_MESSAGE = _(
    "Too many failed sign-in attempts. Please wait 10 minutes and try again."
)
SIGNUP_THROTTLE_MESSAGE = _(
    "Too many accounts created from this connection. Please try again later."
)


def _client_ip(request: HttpRequest) -> str:
    return request.META.get("REMOTE_ADDR") or "unknown"


def set_language(request: HttpRequest) -> HttpResponse:
    """Use Django's language POST, then persist it on the user's profile."""
    response = django_set_language(request)
    if request.method == "POST" and request.user.is_authenticated:
        language = request.POST.get("language")
        if language and check_for_language(language):
            Profile.objects.filter(user=request.user).update(language=language)
    return response


def _state_choices(request: HttpRequest) -> list[str]:
    selected = (request.GET.get("state") or request.POST.get("state") or "").strip()
    states = list(distinct_states())
    if selected and not any(item.casefold() == selected.casefold() for item in states):
        states.append(selected)
    return sorted(states, key=str.casefold)


def _district_choices(request: HttpRequest) -> list[str]:
    state = (request.GET.get("state") or request.POST.get("state") or "").strip()
    selected = (request.GET.get("district") or request.POST.get("district") or "").strip()
    districts = list(districts_for(state)) if state else []
    if selected and not any(item.casefold() == selected.casefold() for item in districts):
        districts.append(selected)
    return sorted(districts, key=str.casefold)


class SignupView(View):
    template_name = "accounts/signup.html"
    form_class = SignupForm

    def get_context_data(self, **kwargs):
        context = dict(kwargs)
        context.setdefault("form", self.form_class())
        context.setdefault("throttle_error", None)
        return context

    def get(self, request: HttpRequest) -> HttpResponse:
        if request.user.is_authenticated:
            return redirect(settings.LOGIN_REDIRECT_URL)
        context = self.get_context_data(
            form=self.form_class(
                states=_state_choices(request), districts=_district_choices(request)
            )
        )
        return render(request, self.template_name, context)

    def post(self, request: HttpRequest) -> HttpResponse:
        if request.user.is_authenticated:
            return redirect(settings.LOGIN_REDIRECT_URL)
        if throttles.is_signup_throttled(_client_ip(request)):
            context = self.get_context_data(
                form=self.form_class(
                    request.POST,
                    states=_state_choices(request),
                    districts=_district_choices(request),
                ),
                throttle_error=SIGNUP_THROTTLE_MESSAGE,
            )
            return render(request, self.template_name, context)

        throttles.record_signup(_client_ip(request))
        form = self.form_class(
            request.POST,
            states=_state_choices(request),
            districts=_district_choices(request),
        )
        if not form.is_valid():
            return render(request, self.template_name, self.get_context_data(form=form))

        cleaned = form.cleaned_data
        try:
            user, _profile = services.create_account(
                role=cleaned["role"],
                name=cleaned["name"],
                email=cleaned["email"],
                phone=cleaned["phone"],
                state=cleaned["state"],
                district=cleaned["district"],
                village=cleaned.get("village", ""),
                business_name=cleaned.get("business_name", ""),
                password=cleaned["password"],
            )
        except ValidationError as exc:
            for field, error_list in exc.message_dict.items():
                for error in error_list:
                    form.add_error(field, error)
            return render(request, self.template_name, self.get_context_data(form=form))

        login(request, user)
        messages.success(request, _("Welcome to MandiLink. Your account is ready."))
        return redirect(settings.LOGIN_REDIRECT_URL)


class ThrottledLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def _username(self, request: HttpRequest) -> str:
        return services.normalize_email(request.POST.get("username", ""))

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if (
            request.method == "POST"
            and throttles.is_login_throttled(_client_ip(request), self._username(request))
        ):
            form = self.get_form()
            form.add_error(None, LOGIN_THROTTLE_MESSAGE)
            return self.form_invalid(form)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form) -> HttpResponse:
        throttles.clear_login_failures(
            _client_ip(self.request), self._username(self.request)
        )
        messages.success(self.request, _("You are signed in."))
        return super().form_valid(form)

    def form_invalid(self, form) -> HttpResponse:
        throttles.record_login_failure(
            _client_ip(self.request), self._username(self.request)
        )
        return super().form_invalid(form)


class AccountLogoutView(LogoutView):
    next_page = "/"


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    """Account home plus the Phase 6 marketplace dashboard tabs."""
    context = marketplace_selectors.dashboard_data(
        request.user, active_tab=(request.GET.get("tab") or "").strip()
    )
    for inquiry in context["offers"]:
        inquiry.counterparty_phone = marketplace_services.visible_counterparty_phone(
            inquiry, request.user
        )
    context["has_reserved_listing"] = any(
        getattr(listing, "status", "") == "reserved" for listing in context["listings"]
    )
    return render(request, "accounts/dashboard.html", context)


class ProfileView(View):
    template_name = "accounts/profile.html"
    form_class = ProfileForm

    def _profile(self, request: HttpRequest):
        return services.get_profile(request.user)

    def get(self, request: HttpRequest) -> HttpResponse:
        profile = self._profile(request)
        if profile is None:
            return render(request, "403.html", status=403)
        form = self.form_class(
            states=_state_choices(request),
            districts=_district_choices(request),
            user=request.user,
            profile=profile,
        )
        return render(
            request, self.template_name, {"form": form, "profile": profile}
        )

    def post(self, request: HttpRequest) -> HttpResponse:
        profile = self._profile(request)
        if profile is None:
            return render(request, "403.html", status=403)
        form = self.form_class(
            request.POST,
            states=_state_choices(request),
            districts=_district_choices(request),
            user=request.user,
            profile=profile,
        )
        if not form.is_valid():
            return render(
                request, self.template_name, {"form": form, "profile": profile}
            )
        cleaned = form.cleaned_data
        try:
            services.update_account(
                user=request.user,
                profile=profile,
                name=cleaned["name"],
                email=cleaned["email"],
                phone=cleaned["phone"],
                state=cleaned["state"],
                district=cleaned["district"],
                village=cleaned.get("village", ""),
                business_name=cleaned.get("business_name", ""),
                language=cleaned["language"],
            )
        except ValidationError as exc:
            for field, error_list in exc.message_dict.items():
                for error in error_list:
                    form.add_error(field, error)
            return render(
                request, self.template_name, {"form": form, "profile": profile}
            )
        messages.success(request, _("Your profile has been updated."))
        return redirect("accounts:profile")


@require_GET
def district_options(request: HttpRequest) -> HttpResponse:
    """HTMX fragment for the signup/profile dependent district dropdown."""
    return render(
        request,
        "accounts/_district_options.html",
        {"districts": _district_choices(request)},
    )


signup = SignupView.as_view()
login_view = ThrottledLoginView.as_view()
logout = AccountLogoutView.as_view()
profile = ProfileView.as_view()


class StyledPasswordResetView(PasswordResetView):
    """Password reset with site styling and a safe SMTP failure message."""

    form_class = StyledPasswordResetForm
    template_name = "accounts/password_reset.html"
    success_url = reverse_lazy("accounts:password_reset_done")
    email_template_name = "registration/password_reset_email.html"

    def form_valid(self, form):
        try:
            return super().form_valid(form)
        except SMTPException:
            logger.exception("Password reset email delivery failed")
            form.add_error(
                None,
                _("We could not send the reset email. Please try again later."),
            )
            return self.form_invalid(form)


password_change = PasswordChangeView.as_view(
    form_class=StyledPasswordChangeForm,
    template_name="accounts/password_change.html",
    success_url=reverse_lazy("accounts:profile"),
)
password_reset = StyledPasswordResetView.as_view()
password_reset_done = PasswordResetDoneView.as_view(
    template_name="accounts/password_reset_done.html"
)
password_reset_confirm = PasswordResetConfirmView.as_view(
    form_class=StyledSetPasswordForm,
    template_name="accounts/password_reset_confirm.html",
    success_url=reverse_lazy("accounts:password_reset_complete"),
)
password_reset_complete = PasswordResetCompleteView.as_view(
    template_name="accounts/password_reset_complete.html"
)


__all__ = [
    "dashboard",
    "district_options",
    "login_view",
    "logout",
    "password_change",
    "password_reset",
    "password_reset_complete",
    "password_reset_confirm",
    "password_reset_done",
    "profile",
    "signup",
]
