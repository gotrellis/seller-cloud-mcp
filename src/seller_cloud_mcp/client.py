"""HTTP client for the Sellercloud REST API. It can only read."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from seller_cloud_mcp.config import ConfigError, Settings, normalize_api_url

logger = logging.getLogger(__name__)

TEAM_LOOKUP_URL = "https://api.sellercloud.com/api/server-by-team/"

#: Sellercloud returns at most 50 rows per call, whatever is asked for.
PAGE_SIZE = 50
#: The hourly limit (10,800 calls) is three a second and may be shared by everyone on one IP address.
MAX_CONCURRENCY = 4
#: Orders per profit-and-loss call. The API documents no limit; this keeps each call small.
PROFIT_BATCH = 50
RETRIES = 3
#: A rate-limit reset further away than this is reported to the caller rather than waited out.
MAX_RATE_LIMIT_WAIT = 20.0
_TOKEN_MARGIN = 120.0


class SellercloudError(Exception):
    """A failure whose message is safe and useful to show to the caller."""


class TooManyRecordsError(SellercloudError):
    pass


@dataclass
class Records:
    items: list[dict[str, Any]]
    total: int
    #: False when Sellercloud returned fewer rows than it said there were.
    complete: bool = True


def _reset_wait(response: httpx.Response) -> tuple[float | None, str | None]:
    try:
        raw = response.json().get("RateLimitResetTime")
        # .NET sends seven fractional digits; only whole seconds matter here.
        reset = datetime.fromisoformat(raw[:19]).replace(tzinfo=UTC)
    except (ValueError, AttributeError, TypeError):
        return None, None
    return max(0.0, (reset - datetime.now(UTC)).total_seconds()), raw


class SellercloudClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._base_url = settings.api_url
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=15.0),
            transport=transport,
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        self._token: str | None = None
        self._token_expires = 0.0
        self._sign_in_error: SellercloudError | None = None
        self._auth_lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(MAX_CONCURRENCY)

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- sign-in ------------------------------------------------------------------------------

    async def _resolve_base_url(self) -> str:
        if self._base_url:
            return self._base_url
        try:
            response = await self._http.get(TEAM_LOOKUP_URL, params={"team": self._settings.team})
            response.raise_for_status()
            self._base_url = normalize_api_url(response.json()["RestApiEndpoint"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if isinstance(exc, ConfigError):
                raise SellercloudError("Sellercloud returned an unexpected server address for this team.") from exc
            raise SellercloudError(
                f"Could not find the Sellercloud server for team {self._settings.team!r}. "
                "Check SELLERCLOUD_TEAM, or set SELLERCLOUD_API_URL instead."
            ) from exc
        return self._base_url

    async def _bearer(self, rejected: str | None = None) -> str:
        """A usable token. ``rejected`` is one the API has just refused."""
        async with self._auth_lock:
            if self._token and self._token != rejected and time.monotonic() < self._token_expires:
                return self._token
            # Remembered, so parallel calls and later tools don't repeat a failing password and
            # lock the customer's account.
            if self._sign_in_error:
                raise self._sign_in_error
            base_url = await self._resolve_base_url()
            try:
                response = await self._http.post(
                    f"{base_url}/api/token",
                    json={"Username": self._settings.username, "Password": self._settings.password},
                )
            except httpx.HTTPError as exc:
                raise SellercloudError(f"Could not reach Sellercloud to sign in ({type(exc).__name__}).") from exc
            if response.status_code in (400, 401, 403):
                self._sign_in_error = SellercloudError(
                    f"Sellercloud refused the sign-in (HTTP {response.status_code}). Check the username, password "
                    "and server. If they are right, two-factor authentication or the employee's permissions may "
                    "be blocking API access."
                )
                raise self._sign_in_error
            if response.status_code == 429:
                raise self._rate_limited(response)
            try:
                response.raise_for_status()
                payload = response.json()
                self._token = str(payload["access_token"])
                lifetime = float(payload.get("expires_in") or 1800)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self._token = None
                raise SellercloudError(
                    f"Sellercloud's sign-in did not return a token (HTTP {response.status_code})."
                ) from exc
            self._token_expires = time.monotonic() + max(lifetime - _TOKEN_MARGIN, lifetime / 2)
            return self._token

    # -- requests -----------------------------------------------------------------------------

    @staticmethod
    def _rate_limited(response: httpx.Response) -> SellercloudError:
        _, reset = _reset_wait(response)
        until = f" It resets at {reset}." if reset else ""
        return SellercloudError(f"Sellercloud's hourly API limit (10,800 calls) has been reached.{until}")

    async def _request(
        self, method: str, path: str, params: Mapping[str, Any] | None = None, body: Any = None
    ) -> httpx.Response:
        """Send one read. Private on purpose: ``get`` and ``profit_and_loss`` are the only callers,
        so nothing in this package can reach an endpoint that changes data."""
        query = {key: value for key, value in (params or {}).items() if value is not None and value != []}
        renewed = False
        attempt = 0
        async with self._slots:
            while True:
                attempt += 1
                token = await self._bearer()
                url = f"{await self._resolve_base_url()}/api{path}"
                try:
                    response = await self._http.request(
                        method, url, params=query, json=body, headers={"Authorization": f"Bearer {token}"}
                    )
                except httpx.HTTPError as exc:
                    if attempt >= RETRIES:
                        raise SellercloudError(f"Sellercloud did not answer {path} ({type(exc).__name__}).") from exc
                    await asyncio.sleep(2 ** (attempt - 1))
                    continue
                if response.status_code == 401 and not renewed:
                    renewed = True
                    attempt -= 1
                    await self._bearer(rejected=token)
                    continue
                if response.status_code == 429:
                    wait, _ = _reset_wait(response)
                    if attempt >= RETRIES or wait is None or wait > MAX_RATE_LIMIT_WAIT:
                        raise self._rate_limited(response)
                    await asyncio.sleep(wait + 1)
                    continue
                if response.status_code >= 500 and attempt < RETRIES:
                    await asyncio.sleep(2 ** (attempt - 1))
                    continue
                return response

    @staticmethod
    def _parse(response: httpx.Response, path: str) -> Any:
        status = response.status_code
        if status in (401, 403):
            raise SellercloudError(
                f"The Sellercloud employee is not allowed to read {path} (HTTP {status}). "
                "Ask a Sellercloud admin to grant view permission for this data."
            )
        if status == 404:
            raise SellercloudError(f"Sellercloud found nothing at {path} (HTTP 404). Check the id.")
        if status != 200:
            raise SellercloudError(f"Sellercloud answered {path} with HTTP {status}.")
        try:
            return response.json()
        except ValueError as exc:
            raise SellercloudError(f"Sellercloud's answer to {path} was not JSON.") from exc

    async def get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        return self._parse(await self._request("GET", path, params), path)

    async def profit_and_loss(self, order_ids: Sequence[int]) -> list[dict[str, Any]]:
        """Profit and loss per order. A POST in the API, but it only reads."""
        path = "/Orders/ProfitAndLoss"

        async def batch(ids: Sequence[int]) -> list[dict[str, Any]]:
            rows = self._parse(await self._request("POST", path, body={"Orders": list(ids)}), path)
            if not isinstance(rows, list):
                raise SellercloudError(f"Sellercloud's answer to {path} had an unexpected shape.")
            return rows

        batches = [order_ids[start : start + PROFIT_BATCH] for start in range(0, len(order_ids), PROFIT_BATCH)]
        return [row for rows in await gather(*(batch(ids) for ids in batches)) for row in rows]

    # -- paging -------------------------------------------------------------------------------

    async def _page(self, path: str, params: Mapping[str, Any], page: int, prefix: str) -> tuple[list[dict], int]:
        payload = await self.get(path, {**params, f"{prefix}pageNumber": page, f"{prefix}pageSize": PAGE_SIZE})
        if not isinstance(payload, dict) or not isinstance(payload.get("Items"), list | None):
            raise SellercloudError(f"Sellercloud's answer to {path} had an unexpected shape.")
        items = payload.get("Items") or []
        total = payload.get("TotalResults")
        return items, total if isinstance(total, int) else len(items)

    async def fetch(
        self, path: str, params: Mapping[str, Any], *, limit: int, offset: int = 0, prefix: str = "model."
    ) -> Records:
        """``limit`` rows starting at ``offset``, over as many pages as that takes."""
        first = offset // PAGE_SIZE + 1
        last = (offset + limit - 1) // PAGE_SIZE + 1
        items, total = await self._page(path, params, first, prefix)
        last = min(last, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        rest = await gather(*(self._page(path, params, page, prefix) for page in range(first + 1, last + 1)))
        rows = [*items, *(row for page_items, _ in rest for row in page_items)]
        skip = offset % PAGE_SIZE
        wanted = max(0, min(limit, total - offset))
        rows = rows[skip : skip + limit]
        return Records(rows, total, complete=len(rows) >= wanted)

    async def fetch_all(self, path: str, params: Mapping[str, Any], *, maximum: int, what: str, key: str) -> Records:
        """Every matching row, for a total. Refuses rather than total part of the data.

        Rows are deduplicated by ``key``, because one that is added while the pages are being read
        shifts the others along and would be counted twice.
        """
        items, total = await self._page(path, params, 1, "model.")
        if total > maximum:
            raise TooManyRecordsError(
                f"{total:,} {what} match, more than the {maximum:,} this call may read. Narrow the dates or "
                "filters, or raise max_records, so the totals cover everything."
            )
        pages = range(2, (total + PAGE_SIZE - 1) // PAGE_SIZE + 1)
        rest = await gather(*(self._page(path, params, page, "model.") for page in pages))
        unique = {row.get(key): row for page_items in (items, *(page for page, _ in rest)) for row in page_items}
        return Records(list(unique.values()), total, complete=len(unique) >= total)


async def gather(*coroutines: Any) -> list[Any]:
    """``asyncio.gather`` that stops the other requests as soon as one has failed."""
    tasks = [asyncio.ensure_future(coroutine) for coroutine in coroutines]
    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
