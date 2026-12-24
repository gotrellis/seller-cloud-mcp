from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import order, profit
from fastmcp.exceptions import ToolError

from seller_cloud_mcp.client import SellercloudClient
from seller_cloud_mcp.config import ConfigError, Settings, normalize_api_url


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("https://xx.api.sellercloud.com/rest", "https://xx.api.sellercloud.com/rest"),
        ("https://xx.api.sellercloud.com/rest/api/", "https://xx.api.sellercloud.com/rest"),
        ("https://abc.api.sellercloud.us", "https://abc.api.sellercloud.us/rest"),
    ],
)
def test_api_url_is_normalized(given, expected):
    assert normalize_api_url(given) == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://xx.api.sellercloud.com/rest",
        "https://evil.example/rest",
        "https://sellercloud.com.evil.example/rest",
        "https://evilsellercloud.com/rest",
        "https://xx.api.sellercloud.com@evil.example/rest",
        "https://xx.api.sellercloud.com:8443/rest",
    ],
)
def test_the_password_is_never_sent_to_another_host(url):
    with pytest.raises(ConfigError):
        normalize_api_url(url)


def test_missing_settings_are_named():
    with pytest.raises(ConfigError, match=r"SELLERCLOUD_PASSWORD.*SELLERCLOUD_TEAM"):
        Settings.from_env({"SELLERCLOUD_USERNAME": "reporter"})


def test_the_password_is_not_in_the_settings_repr():
    assert "hunter2" not in repr(Settings("reporter", "hunter2", team="acme"))


def test_the_server_is_found_from_the_team_name(api):
    api.collections["/Companies"] = [{"ID": 1}]

    async def run():
        client = SellercloudClient(Settings("reporter", "hunter2", team="acme"), transport=httpx.MockTransport(api))
        return await client.fetch("/Companies", {}, limit=10)

    assert asyncio.run(run()).total == 1


def test_parallel_requests_share_one_sign_in(api, call):
    api.collections["/Orders"] = [order(i) for i in range(400)]
    call("get_sales_summary", date_from="2026-11-01", date_to="2026-11-30", group_by=["month"])
    assert api.sign_ins == 1


def test_an_expired_token_is_renewed_once(api, call):
    api.collections["/Companies"] = [{"ID": 1, "CompanyName": "Acme"}]
    api.revoked = {"token-1"}
    assert call("list_companies")["data"][0]["company"] == "Acme"
    assert api.sign_ins == 2


def test_a_token_that_is_always_refused_ends_in_a_permission_error(api, call):
    api.collections["/Companies"] = [{"ID": 1}]
    api.revoked = {"token-1", "token-2"}
    with pytest.raises(ToolError, match="not allowed to read /Companies"):
        call("list_companies")


def test_a_refused_password_is_tried_once_and_not_echoed(api, call):
    api.token_status = 400
    for _ in range(3):
        with pytest.raises(ToolError, match="refused the sign-in") as error:
            call("list_companies")
        assert "hunter2" not in str(error.value) and "secret-echo" not in str(error.value)
    assert api.sign_ins == 1


def test_temporary_failures_are_retried(api, call):
    api.collections["/Companies"] = [{"ID": 1}]
    api.failures = [httpx.Response(503), httpx.ConnectError("down")]
    assert call("list_companies")["total_matching"] == 1


def test_a_lasting_failure_is_reported(api, call):
    api.failures = [httpx.Response(500)] * 3
    with pytest.raises(ToolError, match="HTTP 500"):
        call("list_companies")


def _limited(seconds: float) -> httpx.Response:
    reset = datetime.now(UTC) + timedelta(seconds=seconds)
    # .NET's seven fractional digits
    stamp = f"{reset:%Y-%m-%dT%H:%M:%S}.9856571Z"
    return httpx.Response(429, json={"Error": "Too many requests.", "RateLimitResetTime": stamp})


def test_a_short_rate_limit_is_waited_out(api, call):
    api.collections["/Companies"] = [{"ID": 1}]
    api.failures = [_limited(5)]
    assert call("list_companies")["total_matching"] == 1


def test_a_long_rate_limit_is_reported_with_its_reset(api, call):
    api.failures = [_limited(1800)]
    with pytest.raises(ToolError, match=r"hourly API limit.*resets at"):
        call("list_companies")
    assert len(api.requests) == 1


def test_a_list_reads_only_the_pages_it_needs(api, call):
    api.collections["/Orders"] = [order(i) for i in range(500)]
    answer = call("list_orders", limit=60, offset=30)
    assert [row["order_id"] for row in answer["data"]] == list(range(30, 90))
    assert (answer["total_matching"], answer["returned"], answer["has_more"]) == (500, 60, True)
    assert len(api.requests) == 2


def test_the_end_of_a_list(api, call):
    api.collections["/Orders"] = [order(i) for i in range(70)]
    answer = call("list_orders", limit=50, offset=60)
    assert (answer["returned"], answer["has_more"]) == (10, False)
    assert call("list_orders", offset=500)["data"] == []


def test_profit_is_asked_for_in_batches(api, call):
    api.profit = {i: profit(i) for i in range(120)}
    answer = call("get_order_profit", order_ids=[*range(121), 0])
    assert len(answer["data"]) == 120
    assert answer["missing_order_ids"] == [120]
    assert len(api.requests) == 3
