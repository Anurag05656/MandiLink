"""Role guards for farmer-only and buyer-only pages."""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _

from .models import Role
from .services import has_role


def _denied(request: HttpRequest, role: str) -> HttpResponse:
    label=_("farmer") if role == Role.FARMER else "buyer"
    return render(
        request,
        "403.html",
        {"required_role": role, "required_role_label": label},
        status=403,
    )


def role_required(role: str):
    """Require an authenticated user with the given profile role."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request: HttpRequest, *args, **kwargs):
            if not has_role(request.user, role):
                return _denied(request, role)
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def farmer_required(view_func):
    return role_required(Role.FARMER)(view_func)


def buyer_required(view_func):
    return role_required(Role.BUYER)(view_func)


class RoleRequiredMixin(LoginRequiredMixin):
    """Class-based equivalent of :func:`role_required`."""

    required_role: str = Role.FARMER

    def dispatch(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not has_role(request.user, self.required_role):
            return _denied(request, self.required_role)
        return super().dispatch(request, *args, **kwargs)


class FarmerRequiredMixin(RoleRequiredMixin):
    required_role = Role.FARMER


class BuyerRequiredMixin(RoleRequiredMixin):
    required_role = Role.BUYER


__all__ = [
    "BuyerRequiredMixin",
    "FarmerRequiredMixin",
    "RoleRequiredMixin",
    "buyer_required",
    "farmer_required",
    "role_required",
]
