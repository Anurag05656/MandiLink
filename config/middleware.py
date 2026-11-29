"""Small middleware that supplies a per-request CSP nonce."""

from __future__ import annotations

import base64
import secrets

from django.conf import settings
from django.utils.deprecation import MiddlewareMixin


class ContentSecurityPolicyMiddleware(MiddlewareMixin):
    """Set ``request.csp_nonce`` and emit the configured CSP header in production.

    The nonce is generated for every request, including error responses, so inline
    scripts can opt in with ``nonce="{{ csp_nonce }}"``. Development leaves the
    header off while still exposing the nonce, which keeps local debugging simple.
    """

    def process_request(self, request):
        request.csp_nonce = base64.b64encode(secrets.token_bytes(18)).decode("ascii")
        return None

    def process_response(self, request, response):
        if getattr(settings, "CSP_ENABLED", False) and "Content-Security-Policy" not in response:
            policy = getattr(settings, "CSP_POLICY", "")
            if policy:
                response["Content-Security-Policy"] = policy.format(
                    nonce=getattr(request, "csp_nonce", "")
                )
        return response
