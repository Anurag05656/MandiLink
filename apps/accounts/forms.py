"""Signup, login and profile forms using only Django's built-in auth stack."""

from __future__ import annotations

from smtplib import SMTPException

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
)
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.template import loader
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from .models import Language, Role
from .services import normalize_email

INPUT_CLASS = (
    "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 "
    "text-base text-ink"
)
SELECT_CLASS = "mt-1 min-h-12 w-full rounded-xl border border-line bg-cream px-3 text-base text-ink"

PASSWORD_HELP = _("Use 8+ characters. Avoid common, numeric, or personal details.")
CURRENT_PASSWORD_ERROR = _(
    "Choose a new password different from your current password."
)

PHONE_ERROR = _("Enter a 10-digit Indian mobile number, e.g. 9876543210. Do not include +91.")


def _attrs(cls: str, **extra) -> dict[str, str]:
    return {"class": cls, **extra}


def _labeled_choices(values, empty_label: str) -> list[tuple[str, str]]:
    return [("", empty_label), *[(value, value) for value in values]]


class StyledAuthFormMixin:
    """Apply the site input style to Django's built-in auth form fields."""

    placeholders: dict[str, str] = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs.update(_attrs(INPUT_CLASS))
            placeholder = self.placeholders.get(name)
            if placeholder:
                field.widget.attrs.setdefault("placeholder", placeholder)
            if name == "new_password1":
                field.help_text = PASSWORD_HELP
            elif name in {"password", "password2", "new_password2", "old_password"}:
                field.help_text = ""


class StyledPasswordResetForm(StyledAuthFormMixin, PasswordResetForm):
    placeholders = {"email": _("you@example.com")}

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        """Send without Django's silent failure, so the view can report it."""
        subject = "".join(
            loader.render_to_string(subject_template_name, context).splitlines()
        )
        body = loader.render_to_string(email_template_name, context)
        message = EmailMultiAlternatives(subject, body, from_email, [to_email])
        if html_email_template_name is not None:
            message.attach_alternative(
                loader.render_to_string(html_email_template_name, context),
                "text/html",
            )
        try:
            message.send()
        except Exception as exc:
            raise SMTPException("Password reset email delivery failed") from exc


class StyledPasswordChangeForm(StyledAuthFormMixin, PasswordChangeForm):
    placeholders = {
        "old_password": _("Current password"),
        "new_password1": _("New password"),
        "new_password2": _("Confirm new password"),
    }

    def clean(self):
        cleaned = super().clean()
        new_password = cleaned.get("new_password1")
        if new_password and self.user.check_password(new_password):
            self.add_error("new_password1", CURRENT_PASSWORD_ERROR)
        return cleaned


class StyledSetPasswordForm(StyledAuthFormMixin, SetPasswordForm):
    placeholders = {
        "new_password1": _("New password"),
        "new_password2": _("Confirm new password"),
    }


class SignupForm(forms.Form):
    """Create a User + Profile atomically; all role-specific rules live here."""

    role = forms.ChoiceField(
        label=_("Account type"),
        choices=Role.choices,
        widget=forms.RadioSelect(attrs={"class": "sr-only"}),
    )
    name = forms.CharField(
        label=_("Full name"),
        max_length=150,
        widget=forms.TextInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="name", placeholder=_("Your name"))
        ),
        error_messages={"required": _("Enter your full name.")},
    )
    email = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="email", placeholder=_("you@example.com"))
        ),
        error_messages={"required": _("Enter your email address.")},
    )
    phone = forms.RegexField(
        label=_("Mobile number"),
        regex=r"^[6-9]\d{9}$",
        max_length=10,
        widget=forms.TextInput(
            attrs=_attrs(
                INPUT_CLASS,
                inputmode="numeric",
                autocomplete="tel",
                placeholder=_("9876543210"),
            )
        ),
        error_messages={
            "invalid": PHONE_ERROR,
            "max_length": PHONE_ERROR,
            "required": _("Enter your mobile number."),
        },
    )
    state = forms.ChoiceField(
        label=_("State"),
        widget=forms.Select(
            attrs=_attrs(
                SELECT_CLASS,
                **{
                    "hx-get": reverse_lazy("accounts:districts"),
                    "hx-trigger": "change",
                    "hx-target": "#id_district",
                    "hx-swap": "innerHTML",
                },
            )
        ),
        error_messages={"required": _("Choose your state.")},
    )
    district = forms.ChoiceField(
        label=_("District"),
        widget=forms.Select(attrs=_attrs(SELECT_CLASS, id="id_district")),
        error_messages={"required": _("Choose your district.")},
    )
    village = forms.CharField(
        label=_("Village"),
        max_length=120,
        required=False,
        widget=forms.TextInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="address-level3", placeholder=_("Your village"))
        ),
    )
    business_name = forms.CharField(
        label=_("Business name"),
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs=_attrs(
                INPUT_CLASS,
                autocomplete="organization",
                placeholder=_("FPO, shop or firm name"),
            )
        ),
    )
    password = forms.CharField(
        label=_("Password"),
        widget=forms.PasswordInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="new-password")
        ),
        help_text=PASSWORD_HELP,
    )
    password2 = forms.CharField(
        label=_("Confirm password"),
        widget=forms.PasswordInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="new-password")
        ),
    )

    def __init__(self, *args, states=(), districts=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["state"].choices = _labeled_choices(states, _("Select state"))
        self.fields["district"].choices = _labeled_choices(districts, _("Select district"))
        self._mark_invalid_fields()

    def _mark_invalid_fields(self) -> None:
        if not self.is_bound:
            return
        for name, field in self.fields.items():
            if name not in self.errors:
                continue
            described_by = [f"id_{name}-error"]
            if field.help_text:
                described_by.append(f"id_{name}-hint")
            field.widget.attrs.update(
                {"aria-invalid": "true", "aria-describedby": " ".join(described_by)}
            )

    def clean_email(self) -> str:
        value = normalize_email(self.cleaned_data.get("email"))
        if not value:
            return value
        try:
            validate_email(value)
        except ValidationError as exc:
            raise ValidationError(_("Enter a valid email address.")) from exc
        User = get_user_model()
        if User.objects.filter(username__iexact=value).exists() or User.objects.filter(
            email__iexact=value
        ).exists():
            raise ValidationError(_("An account with this email already exists."))
        return value

    def clean_phone(self) -> str:
        return (self.cleaned_data.get("phone") or "").strip()

    def clean(self) -> dict:
        cleaned = super().clean()
        role = cleaned.get("role")
        if role == Role.FARMER and not (cleaned.get("village") or "").strip():
            self.add_error("village", _("Farmers must add their village."))
        if role == Role.BUYER and not (cleaned.get("business_name") or "").strip():
            self.add_error("business_name", _("Buyers must add a business name."))

        password = cleaned.get("password")
        if password:
            User = get_user_model()
            provisional = User(
                username=cleaned.get("email") or "",
                email=cleaned.get("email") or "",
                first_name=cleaned.get("name") or "",
            )
            try:
                validate_password(password, user=provisional)
            except ValidationError as exc:
                self.add_error("password", exc.messages[0])
            if password != cleaned.get("password2"):
                self.add_error("password2", _("Passwords do not match."))
        return cleaned


class EmailAuthenticationForm(AuthenticationForm):
    """Authenticate the built-in ``username`` field with an email address."""

    username = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(
            attrs=_attrs(INPUT_CLASS, autocomplete="username", placeholder=_("you@example.com"))
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password"].widget.attrs.update(
            _attrs(
                INPUT_CLASS,
                autocomplete="current-password",
                placeholder=_("Your password"),
            )
        )
        self.fields["password"].help_text = ""

    def clean_username(self) -> str:
        return normalize_email(self.cleaned_data.get("username"))


class ProfileForm(forms.Form):
    """Edit the user's own contact details and language preference."""

    name = forms.CharField(
        label=_("Full name"),
        max_length=150,
        widget=forms.TextInput(attrs=_attrs(INPUT_CLASS, autocomplete="name")),
    )
    email = forms.EmailField(
        label=_("Email address"),
        widget=forms.EmailInput(attrs=_attrs(INPUT_CLASS, autocomplete="email")),
    )
    phone = forms.RegexField(
        label=_("Mobile number"),
        regex=r"^[6-9]\d{9}$",
        max_length=10,
        widget=forms.TextInput(attrs=_attrs(INPUT_CLASS, inputmode="numeric")),
        error_messages={"invalid": PHONE_ERROR, "max_length": PHONE_ERROR},
    )
    state = forms.ChoiceField(
        label=_("State"),
        widget=forms.Select(
            attrs=_attrs(
                SELECT_CLASS,
                **{
                    "hx-get": reverse_lazy("accounts:districts"),
                    "hx-trigger": "change",
                    "hx-target": "#id_district",
                    "hx-swap": "innerHTML",
                },
            )
        ),
    )
    district = forms.ChoiceField(
        label=_("District"),
        widget=forms.Select(attrs=_attrs(SELECT_CLASS, id="id_district")),
    )
    village = forms.CharField(
        label=_("Village"),
        max_length=120,
        required=False,
        widget=forms.TextInput(attrs=_attrs(INPUT_CLASS)),
    )
    business_name = forms.CharField(
        label=_("Business name"),
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs=_attrs(INPUT_CLASS)),
    )
    language = forms.ChoiceField(
        label=_("Preferred language"),
        choices=Language.choices,
        widget=forms.Select(attrs=_attrs(SELECT_CLASS)),
        help_text=_("Hindi text is available on the site; this stores your preference."),
    )

    def __init__(self, *args, user=None, profile=None, states=(), districts=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.profile = profile
        self.fields["state"].choices = _labeled_choices(states, _("Select state"))
        self.fields["district"].choices = _labeled_choices(districts, _("Select district"))
        if not self.is_bound and user is not None and profile is not None:
            self.initial.update(
                {
                    "name": user.first_name,
                    "email": user.email,
                    "phone": profile.phone,
                    "state": profile.state,
                    "district": profile.district,
                    "village": profile.village,
                    "business_name": profile.business_name,
                    "language": profile.language,
                }
            )
        self._mark_invalid_fields()

    def _mark_invalid_fields(self) -> None:
        if not self.is_bound:
            return
        for name, field in self.fields.items():
            if name not in self.errors:
                continue
            described_by = [f"id_{name}-error"]
            if field.help_text:
                described_by.append(f"id_{name}-hint")
            field.widget.attrs.update(
                {"aria-invalid": "true", "aria-describedby": " ".join(described_by)}
            )

    def clean_email(self) -> str:
        value = normalize_email(self.cleaned_data.get("email"))
        User = get_user_model()
        qs = User.objects.filter(username__iexact=value) | User.objects.filter(
            email__iexact=value
        )
        if self.user is not None:
            qs = qs.exclude(pk=self.user.pk)
        if qs.exists():
            raise ValidationError(_("An account with this email already exists."))
        return value

    def clean_phone(self) -> str:
        return (self.cleaned_data.get("phone") or "").strip()

    def clean(self) -> dict:
        cleaned = super().clean()
        role = getattr(self.profile, "role", None)
        if role == Role.FARMER and not (cleaned.get("village") or "").strip():
            self.add_error("village", _("Farmers must add their village."))
        if role == Role.BUYER and not (cleaned.get("business_name") or "").strip():
            self.add_error("business_name", _("Buyers must add a business name."))
        return cleaned


__all__ = ["EmailAuthenticationForm", "ProfileForm", "SignupForm"]
