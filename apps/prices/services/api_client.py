"""HTTP client for the data.gov.in Agmarknet daily price resource.

The API key is server-side only. Nothing in this module logs the key, a URL containing
it, or a response body; exception details are reduced to their type name. See
docs/api_notes.md for the confirmed response shape and failure modes.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class DataGovAPIError(RuntimeError):
    """A failed API call. Messages never contain the key or a full request URL."""


def redact_key(text: object) -> str:
    """Remove the configured key and any ``api-key=...`` query value from text."""
    value = str(text)
    key = getattr(settings, "DATA_GOV_API_KEY", "")
    if key:
        value = value.replace(key, "***REDACTED***")
    return re.sub(r"(api-key=)[^&\s'\"]+", r"\1***REDACTED***", value)


class DataGovClient:
    """Paginated, retrying client. ``http_client`` can be a fake in tests."""

    BASE_URL = "https://api.data.gov.in/resource/"
    DEFAULT_LIMIT = 1000
    TIMEOUT = 15
    MAX_RETRIES = 3
    # The resource stalls on the default python-httpx user agent. An explicit,
    # identifiable header is accepted and keeps the key server-side.
    USER_AGENT = "MandiLink/1.0 (daily mandi price sync)"
    HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

    def __init__(
        self,
        api_key: str | None = None,
        resource_id: str | None = None,
        *,
        http_client: Any | None = None,
        timeout: float = TIMEOUT,
        max_retries: int = MAX_RETRIES,
        backoff: float = 1.0,
    ) -> None:
        self.api_key = (
            settings.DATA_GOV_API_KEY if api_key is None else api_key
        )
        self.resource_id = (
            settings.DATA_GOV_RESOURCE_ID if resource_id is None else resource_id
        )
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self._owns_client = http_client is None
        self.headers = dict(self.HEADERS)
        self._http_client = http_client or httpx.Client(
            timeout=timeout, headers=self.headers
        )

    @property
    def url(self) -> str:
        return self.BASE_URL + str(self.resource_id)

    def close(self) -> None:
        if self._owns_client:
            self._http_client.close()

    def fetch_page(
        self,
        *,
        limit: int,
        offset: int = 0,
        filters: dict[str, str] | None = None,
    ) -> dict:
        """Fetch one page, retrying transport errors, 429s, 5xx and non-JSON bodies."""
        params: dict[str, Any] = {
            "api-key": self.api_key,
            "format": "json",
            "limit": limit,
            "offset": offset,
        }
        for name, value in (filters or {}).items():
            if value:
                params[f"filters[{name}]"] = value

        attempts = self.max_retries + 1
        for attempt in range(attempts):
            if attempt:
                time.sleep(self.backoff * (2 ** (attempt - 1)))
            try:
                response = self._http_client.get(
                    self.url,
                    params=params,
                    timeout=self.timeout,
                    headers=self.headers,
                )
            except httpx.HTTPError as exc:
                # httpx error strings include the URL (and therefore the key).
                logger.warning(
                    "data.gov.in transport error (%s), attempt %s/%s",
                    type(exc).__name__,
                    attempt + 1,
                    attempts,
                )
                continue

            status = getattr(response, "status_code", None)
            if status == 200:
                try:
                    payload = response.json()
                except ValueError:
                    logger.warning("data.gov.in returned a non-JSON body; retrying")
                    continue
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("records"), list
                ):
                    raise DataGovAPIError("Unexpected response shape from data.gov.in")
                return payload

            if status == 429 or (status is not None and 500 <= status < 600):
                logger.warning("data.gov.in returned HTTP %s; retrying", status)
                continue
            raise DataGovAPIError(f"data.gov.in returned HTTP {status}")

        raise DataGovAPIError(
            f"data.gov.in request failed after {self.max_retries} retries"
        )

    def iter_records(
        self,
        *,
        state: str | None = None,
        commodity: str | None = None,
        limit: int | None = None,
    ) -> Iterator[dict]:
        """Yield raw records across all pages until a short page is returned."""
        page_size = limit or self.DEFAULT_LIMIT
        if page_size <= 0:
            raise ValueError("limit must be a positive integer")

        filters: dict[str, str] = {}
        if state:
            filters["state"] = state
        if commodity:
            filters["commodity"] = commodity

        offset = 0
        while True:
            payload = self.fetch_page(limit=page_size, offset=offset, filters=filters)
            rows = [row for row in payload.get("records", []) if isinstance(row, dict)]
            yield from rows

            # A short page is the primary stop condition; total is a safety net.
            if len(rows) < page_size:
                break
            offset += len(rows)
            total = payload.get("total")
            if isinstance(total, int) and offset >= total:
                break

    def fetch_all(
        self,
        *,
        state: str | None = None,
        commodity: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        return list(self.iter_records(state=state, commodity=commodity, limit=limit))
