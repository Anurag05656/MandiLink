"""User profiles and role data for MandiLink."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.validators import RegexValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

PHONE_VALIDATOR = RegexValidator(
    regex=r"^[6-9]\d{9}$",
    message=_("Enter a 10-digit Indian mobile number, e.g. 9876543210. Do not include +91."),
)


class Role(models.TextChoices):
    FARMER = "farmer", _("Farmer")
    BUYER = "buyer", _("Buyer")


class Language(models.TextChoices):
    ENGLISH = "en", _("English")
    HINDI = "hi", _("हिंदी")
    PUNJABI = "pa", _("ਪੰਜਾਬੀ")


class Profile(models.Model):
    """Role and contact details attached to Django's built-in ``User``."""

    user = models.OneToOneField(
        get_user_model(),
        on_delete=models.CASCADE,
        related_name="profile",
        verbose_name=_("User"),
    )
    role = models.CharField(max_length=10, choices=Role.choices, verbose_name=_("Role"))
    phone = models.CharField(
        max_length=10,
        validators=[PHONE_VALIDATOR],
        verbose_name=_("Mobile number"),
        help_text=_("10 digits, starting with 6–9. Do not include +91."),
    )
    state = models.CharField(max_length=100, verbose_name=_("State"))
    district = models.CharField(max_length=100, verbose_name=_("District"))
    village = models.CharField(
        max_length=120, blank=True, default="", verbose_name=_("Village")
    )
    business_name = models.CharField(
        max_length=150, blank=True, default="", verbose_name=_("Business name")
    )
    language = models.CharField(
        max_length=5,
        choices=Language.choices,
        default=Language.ENGLISH,
        verbose_name=_("Preferred language"),
    )
    is_verified = models.BooleanField(
        default=False,
        verbose_name=_("Verified buyer"),
        help_text=_("Staff-set. Only verified buyers display a Verified badge."),
    )

    class Meta:
        ordering = ["user__first_name", "user__username"]
        verbose_name=_("profile")
        verbose_name_plural = "profiles"

    def __str__(self) -> str:
        return f"{self.user.get_full_name() or self.user.username} ({self.get_role_display()})"

    def clean(self) -> None:
        """Keep admin-created profiles consistent with signup rules."""
        from django.core.exceptions import ValidationError

        super().clean()
        if self.role == Role.FARMER and not self.village.strip():
            raise ValidationError({"village": _("Farmers must add their village.")})
        if self.role == Role.BUYER and not self.business_name.strip():
            raise ValidationError({"business_name": _("Buyers must add a business name.")})
        if self.role != Role.BUYER:
            self.is_verified = False


__all__ = ["Language", "PHONE_VALIDATOR", "Profile", "Role"]
