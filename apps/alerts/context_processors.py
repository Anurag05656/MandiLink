"""Template context for the authenticated navbar notification bell."""

from __future__ import annotations

from .selectors import notification_summary


def notification_bell(request):
    """Expose unread count and recent messages to every signed-in page."""
    user = getattr(request, "user", None)
    if not getattr(user, "is_authenticated", False):
        return {}
    unread_count, notifications = notification_summary(user)
    return {
        "bell_unread_count": unread_count,
        "bell_notifications": notifications,
    }


__all__ = ["notification_bell"]
