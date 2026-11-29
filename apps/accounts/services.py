"""Testable account operations. Views call these; they stay free of request logic."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _

from .models import Language, Profile, Role


def normalize_email(value: str) -> str:
    """Use the email as the built-in username, normalised for uniqueness."""
    return (value or "").strip().lower()


def get_profile(user) -> Profile | None:
    """Return a user's profile, or ``None`` for legacy/admin-only users."""
    if not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.profile
    except Profile.DoesNotExist:
        return None


def has_role(user, role: str) -> bool:
    profile = get_profile(user)
    return profile is not None and profile.role == role


def _place(value: str) -> str:
    return (value or "").strip()


@transaction.atomic
def create_account(
    *,
    role: str,
    name: str,
    email: str,
    phone: str,
    state: str,
    district: str,
    village: str = "",
    business_name: str = "",
    language: str = Language.ENGLISH,
    password: str,
) -> tuple[object, Profile]:
    """Create ``User`` and ``Profile`` together; either both exist or neither does."""
    if role not in Role.values:
        raise ValidationError({"role": _("Choose Farmer or Buyer.")})

    username = normalize_email(email)
    User = get_user_model()
    user = User(
        username=username,
        email=username,
        first_name=_place(name)[:150],
    )
    user.set_password(password)
    try:
        user.save()
    except IntegrityError as exc:
        raise ValidationError(
            {"email": _("An account with this email already exists.")}
        ) from exc

    profile = Profile.objects.create(
        user=user,
        role=role,
        phone=_place(phone),
        state=_place(state),
        district=_place(district),
        village=_place(village) if role == Role.FARMER else "",
        business_name=_place(business_name) if role == Role.BUYER else "",
        language=language or Language.ENGLISH,
        is_verified=False,
    )
    return user, profile


@transaction.atomic
def update_account(
    *,
    user,
    profile: Profile,
    name: str,
    email: str,
    phone: str,
    state: str,
    district: str,
    village: str,
    business_name: str,
    language: str,
) -> tuple[object, Profile]:
    """Update both built-in user fields and the profile in one transaction."""
    username = normalize_email(email)
    user.username = username
    user.email = username
    user.first_name = _place(name)[:150]

    profile.phone = _place(phone)
    profile.state = _place(state)
    profile.district = _place(district)
    profile.village = _place(village) if profile.role == Role.FARMER else ""
    profile.business_name = (
        _place(business_name) if profile.role == Role.BUYER else ""
    )
    profile.language = language or Language.ENGLISH

    try:
        user.save()
    except IntegrityError as exc:
        raise ValidationError(
            {"email": _("An account with this email already exists.")}
        ) from exc
    profile.save()
    return user, profile


__all__ = [
    "create_account",
    "get_profile",
    "has_role",
    "normalize_email",
    "update_account",
]
