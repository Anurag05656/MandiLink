"""HTTP client for the Dharun mirror of Agmarknet daily mandi prices.

The mirror republishes the official data.gov.in Agmarknet resource, refreshed
every three hours. It is keyless and blocks GitHub/Render datacenter IPs less
than the source API. Nothing in this module logs credentials or full request
URLs; see docs/api_notes.md for the confirmed response shape.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class DharunAPIError(RuntimeError):
    """A failed API call. Messages never contain credentials or a full request URL."""


def redact_secrets(text: object) -> str:
    """Remove query/key/header-shaped secrets from text before it is logged."""
    value = str(text)
    value = re.sub(r"(?i)(api-key=)[^&\s'\"]+", r"\1***REDACTED***", value)
    value = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._-]+", r"\1***REDACTED***", value)
    return re.sub(
        r"(?i)(authorization:\s*)(bearer\s+)?[^\s]+",
        lambda match: f"{match.group(1)}{match.group(2) or ''}***REDACTED***",
        value,
    )


class DharunClient:
    """Fetches one complete daily snapshot, partitioned by commodity.

    ``/v1/mandi`` has a 1,000-row cap and no offset, but
    ``/v1/mandi/commodities`` lists every commodity reported on the latest day.
    Requesting each commodity separately yields the full snapshot without
    pagination; ``meta.total`` is checked so truncation fails the sync.
    """

    BASE_URL = "https://api.dharun.dev/v1/mandi"
    COMMODITIES_PATH = "/commodities"
    DEFAULT_LIMIT = 1000
    TIMEOUT = 15
    MAX_RETRIES = 3
    USER_AGENT = "MandiLink/1.0 (daily mandi price sync)"
    HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

    def __init__(
        self,
        *,
        http_client: Any | None = None,
        base_url: str | None = None,
        timeout: float = TIMEOUT,
        max_retries: int = MAX_RETRIES,
        backoff: float = 1.0,
    ) -> None:
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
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
        return self.base_url

    @property
    def commodities_url(self) -> str:
        return self.base_url + self.COMMODITIES_PATH

    def close(self) -> None:
        if self._owns_client:
            self._http_client.close()

    def _get(self, url: str, params: dict[str, Any]) -> dict:
        """Fetch one JSON envelope, retrying transport errors, 429s and 5xx."""
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            if attempt:
                time.sleep(self.backoff * (2 ** (attempt - 1)))
            try:
                response = self._http_client.get(
                    url,
                    params=params,
                    timeout=self.timeout,
                    headers=self.headers,
                )
            except httpx.HTTPError as exc:
                # Error strings can include the URL; log only the exception type.
                logger.warning(
                    "api.dharun.dev transport error (%s), attempt %s/%s",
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
                    logger.warning("api.dharun.dev returned a non-JSON body; retrying")
                    continue
                if (
                    not isinstance(payload, dict)
                    or not isinstance(payload.get("data"), list)
                    or not isinstance(payload.get("meta"), dict)
                ):
                    raise DharunAPIError("Unexpected response shape from api.dharun.dev")
                return payload

            if status == 429 or (status is not None and 500 <= status < 600):
                logger.warning("api.dharun.dev returned HTTP %s; retrying", status)
                continue
            raise DharunAPIError(f"api.dharun.dev returned HTTP {status}")

        raise DharunAPIError(
            f"api.dharun.dev request failed after {self.max_retries} retries"
        )

    def fetch_commodities(self, *, state: str | None = None) -> list[str]:
        """Return every commodity reported on the API's latest day."""
        params: dict[str, Any] = {}
        if state:
            params["state"] = state
        payload = self._get(self.commodities_url, params)
        return [
            row["commodity"]
            for row in payload["data"]
            if isinstance(row, dict) and row.get("commodity")
        ]

    def fetch_page(
        self,
        *,
        commodity: str,
        state: str | None = None,
        limit: int | None = None,
    ) -> dict:
        """Fetch one commodity's rows. There is no offset on this endpoint."""
        page_size = self.DEFAULT_LIMIT if limit is None else limit
        params: dict[str, Any] = {"commodity": commodity, "limit": page_size}
        if state:
            params["state"] = state
        return self._get(self.url, params)

    def iter_records(
        self,
        *,
        state: str | None = None,
        commodity: str | None = None,
        limit: int | None = None,
    ) -> Iterator[dict]:
        """Yield raw records for the complete latest-day snapshot."""
        page_size = self.DEFAULT_LIMIT if limit is None else limit
        if (
            isinstance(page_size, bool)
            or not isinstance(page_size, int)
            or not 1 <= page_size <= self.DEFAULT_LIMIT
        ):
            raise ValueError(f"limit must be between 1 and {self.DEFAULT_LIMIT}")

        names = [commodity] if commodity else self.fetch_commodities(state=state)

        for name in names:
            payload = self.fetch_page(
                commodity=name, state=state, limit=page_size
            )
            rows = [row for row in payload["data"] if isinstance(row, dict)]
            total = payload["meta"].get("total")
            if isinstance(total, int) and total > len(rows):
                raise DharunAPIError(
                    f"{name} returned {len(rows)} of {total} rows; narrow the request"
                )
            yield from rows

    def fetch_all(
        self,
        *,
        state: str | None = None,
        commodity: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        return list(self.iter_records(state=state, commodity=commodity, limit=limit))
