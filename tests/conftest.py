from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp import Client

from seller_cloud_mcp import client as client_module
from seller_cloud_mcp import server
from seller_cloud_mcp.config import Settings

CONTRACT = json.loads((Path(__file__).parent / "api_contract.json").read_text())


def _template(path: str) -> str:
    return re.sub(r"/\d+", "/{id}", path)


class FakeSellercloud:
    """Pages like the real API, and fails the test on an endpoint or filter the API doesn't have."""

    def __init__(self) -> None:
        self.collections: dict[str, list[dict[str, Any]]] = {}
        self.objects: dict[str, Any] = {}
        self.profit: dict[int, dict[str, Any]] = {}
        self.total_override: int | None = None
        self.failures: list[httpx.Response | Exception] = []
        self.token_status = 200
        self.sign_ins = 0
        self.revoked: set[str] = set()
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.sellercloud.com":
            return httpx.Response(200, json={"RestApiEndpoint": "https://xx.api.sellercloud.com/rest"})
        assert request.url.host == "xx.api.sellercloud.com"
        path = request.url.path.removeprefix("/rest/api")
        assert f"{request.method} {_template(path)}" in CONTRACT["endpoints"], f"{request.method} {path}"
        if path == "/token":
            self.sign_ins += 1
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"message": "secret-echo"})
            assert json.loads(request.content) == {"Username": "reporter", "Password": "hunter2"}
            return httpx.Response(200, json={"access_token": f"token-{self.sign_ins}", "expires_in": 1800})
        self.requests.append(request)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token in self.revoked:
            return httpx.Response(401)
        params = request.url.params
        unknown = set(params) - set(CONTRACT["endpoints"][f"{request.method} {_template(path)}"])
        assert not unknown, f"{path} has no parameter {unknown}"
        if path == "/Orders/ProfitAndLoss":
            ids = json.loads(request.content)["Orders"]
            return httpx.Response(200, json=[self.profit[i] for i in ids if i in self.profit])
        if path in self.collections:
            prefix = "model." if "model.pageSize" in params else ""
            size = min(int(params[f"{prefix}pageSize"]), 50)
            start = (int(params[f"{prefix}pageNumber"]) - 1) * size
            rows = self.collections[path]
            total = len(rows) if self.total_override is None else self.total_override
            return httpx.Response(200, json={"Items": rows[start : start + size], "TotalResults": total})
        key = f"{path}?{params}" if params else path
        if key in self.objects:
            return httpx.Response(200, json=self.objects[key])
        return httpx.Response(404)


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeSellercloud:
    fake = FakeSellercloud()
    settings = Settings("reporter", "hunter2", api_url="https://xx.api.sellercloud.com/rest")

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(client_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(server, "get_client", lambda: _cached(fake, settings), raising=True)
    fake.client = None  # type: ignore[attr-defined]
    return fake


def _cached(fake: Any, settings: Settings) -> client_module.SellercloudClient:
    if fake.client is None:
        fake.client = client_module.SellercloudClient(settings, transport=httpx.MockTransport(fake))
    return fake.client


@pytest.fixture
def call(api: FakeSellercloud):
    """Call one tool through a real MCP client session."""

    def _call(name: str, **arguments: Any) -> dict[str, Any]:
        async def run() -> dict[str, Any]:
            async with Client(server.mcp) as session:
                result = await session.call_tool(f"sellercloud_{name}", arguments)
                return result.structured_content

        return asyncio.run(run())

    return _call


def order(order_id: int, day: str = "2026-11-02", **changes: Any) -> dict[str, Any]:
    return {
        "ID": order_id,
        "OrderSource": 4,
        "CompanyName": "Acme",
        "StatusCode": 3,
        "ShippingStatus": 3,
        "PaymentStatus": 30,
        "OrderCurrencyCode": 0,
        "TimeOfOrder": f"{day}T10:00:00",
        "ShipDate": f"{day}T18:00:00",
        "GrandTotal": 100.0,
        "ShippingTotal": 10.0,
        "TaxTotal": 5.0,
        "OrderDiscountsTotal": 0.0,
        "FirstName": "Jane",
        "LastName": "Doe",
        "CustomerEmail": "jane@example.com",
        "ShippingState": "NY",
        "ShippingCountry": "US",
        "Items": [{"ProductID": "SKU-1", "Qty": 2, "LineTotal": 85.0}],
        **changes,
    }


def profit(order_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "OrderID": order_id,
        "Channel": 4,
        "CurrencyCode": 0,
        "SettlementDataAvailable": True,
        "ItemCost": "40",
        "Comission": "15",
        "ShippingCost": "5",
        "OrderCost": "60",
        "ProfitLoss": "40",
        "ProfitLossUsd": "40",
        "OrderItems": [{"ProductID": "SKU-1", "QtySold": 2, "Profit": 40, "FinalCostTotal": 60}],
        **changes,
    }
