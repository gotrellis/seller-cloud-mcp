"""Totals over many records, computed here so a model never has to add up rows itself."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from seller_cloud_mcp import codes, shape

ZERO = Decimal(0)


def money(value: Any) -> Decimal | None:
    """A number from Sellercloud, which sends some as text: ``"-1,234.50"``, ``"$5"``, ``"(5.00)"``."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    text = str(value).strip()
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"[^0-9.eE+-]", "", text)
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return -abs(number) if negative else number


def _number(value: Decimal) -> float | int:
    return int(value) if value == value.to_integral_value() else float(round(value, 2))


def _day(value: Any) -> date | None:
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    return parsed if parsed.year > 1 else None


def period(value: Any, unit: str) -> str | None:
    day = _day(value)
    if day is None:
        return None
    if unit == "week":
        day -= timedelta(days=day.weekday())
    elif unit == "month":
        day = day.replace(day=1)
    return day.isoformat()


PERIODS = ("day", "week", "month")


class Totals:
    """Sums per group, plus a grand total per currency."""

    def __init__(self) -> None:
        self._sums: dict[tuple, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
        self._ids: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))

    def add(self, key: tuple, amounts: Mapping[str, Any], distinct: Mapping[str, Any]) -> None:
        sums = self._sums[key]
        for name, value in amounts.items():
            sums[name] += money(value) or ZERO
        for name, value in distinct.items():
            self._ids[key][name].add(value)

    def rows(self, dimensions: Sequence[str]) -> list[dict[str, Any]]:
        out = []
        for key, sums in self._sums.items():
            counts = {name: len(ids) for name, ids in self._ids[key].items()}
            values = {name: _number(value) for name, value in sums.items()}
            out.append({**dict(zip(dimensions, key, strict=True)), **counts, **values})
        return out


def _sorted(rows: list[dict[str, Any]], dimensions: Sequence[str], metric: str) -> list[dict[str, Any]]:
    """By date when there is one, then largest first."""
    times = [name for name in dimensions if name in PERIODS]
    return sorted(rows, key=lambda row: (*(row[name] or "" for name in times), -(row.get(metric) or 0)))


def _order_dimension(order: Mapping[str, Any], name: str, date_field: str) -> Any:
    if name in PERIODS:
        return period(order.get(date_field), name)
    return {
        "channel": lambda: codes.label(codes.CHANNELS, order.get("OrderSource")),
        "company": lambda: order.get("CompanyName"),
        "order_status": lambda: codes.label(codes.ORDER_STATUSES, order.get("StatusCode")),
        "shipping_status": lambda: codes.label(codes.ORDER_SHIPPING_STATUSES, order.get("ShippingStatus")),
        "state": lambda: order.get("ShippingState"),
        "country": lambda: order.get("ShippingCountry"),
    }[name]()


def is_sale(order: Mapping[str, Any]) -> bool:
    return order.get("StatusCode") not in codes.NON_SALE_ORDER_STATUSES


def _currency(order: Mapping[str, Any]) -> str | None:
    return codes.label(codes.CURRENCIES, order.get("OrderCurrencyCode"))


def _units(order: Mapping[str, Any]) -> int:
    return sum(item.get("Qty") or 0 for item in order.get("Items") or [])


def sales(
    orders: Iterable[Mapping[str, Any]], group_by: Sequence[str], date_field: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group rows and per-currency totals. ``sku`` in ``group_by`` switches to line-item amounts."""
    dimensions = [*group_by, "currency"]
    groups, totals = Totals(), Totals()
    for order in orders:
        currency = _currency(order)
        amounts = {
            "units": _units(order),
            "grand_total": order.get("GrandTotal"),
            "shipping_total": order.get("ShippingTotal"),
            "tax_total": order.get("TaxTotal"),
            "discount_total": order.get("OrderDiscountsTotal"),
        }
        distinct = {"orders": order.get("ID")}
        totals.add((currency,), amounts, distinct)
        if "sku" not in group_by:
            key = tuple(_order_dimension(order, name, date_field) for name in group_by)
            groups.add((*key, currency), amounts, distinct)
            continue
        for item in order.get("Items") or []:
            key = tuple(
                item.get("ProductID") if name == "sku" else _order_dimension(order, name, date_field)
                for name in group_by
            )
            line = {"units": item.get("Qty"), "item_sales": item.get("LineTotal")}
            groups.add((*key, currency), line, distinct)
    summary = totals.rows(["currency"])
    for row in summary:
        row["average_order_value"] = _ratio(row["grand_total"], row["orders"])
    rows = groups.rows(dimensions)
    if "sku" not in group_by:
        for row in rows:
            row["average_order_value"] = _ratio(row["grand_total"], row["orders"])
    return _sorted(rows, dimensions, "item_sales" if "sku" in group_by else "grand_total"), summary


def _ratio(top: float, bottom: float, scale: int = 1) -> float | None:
    return round(top / bottom * scale, 2) if bottom else None


#: Output column -> field of the API's profit-and-loss answer ("Comission" is the API's spelling).
PROFIT_FIELDS: dict[str, str] = {
    "item_cost": "ItemCost",
    "commission": "Comission",
    "posting_fee": "PostingFee",
    "transaction_fee": "TransactionFee",
    "shipping_cost": "ShippingCost",
    "tax": "Tax",
    "promotion": "Promotion",
    "rebates": "Rebates",
    "adjustments": "Adjustments",
    "drop_ship_fee": "DropShipFee",
    "total_cost": "OrderCost",
    "profit": "ProfitLoss",
    "profit_usd": "ProfitLossUsd",
}

PROFIT_ITEM_FIELDS: dict[str, str] = {
    "units": "QtySold",
    "refunds": "RefundTotal",
    "commission": "ChannelCommission",
    "transaction_fee": "TransactionFee",
    "total_cost": "FinalCostTotal",
    "profit": "Profit",
}


def profit_row(record: Mapping[str, Any]) -> dict[str, Any]:
    amounts = {name: money(record.get(field)) for name, field in PROFIT_FIELDS.items()}
    return {
        "order_id": record.get("OrderID"),
        "channel": codes.label(codes.CHANNELS, record.get("Channel")),
        "currency": codes.label(codes.CURRENCIES, record.get("CurrencyCode")),
        "ship_date": record.get("ShipDate"),
        "is_settled": record.get("SettlementDataAvailable"),
        **{name: None if value is None else _number(value) for name, value in amounts.items()},
    }


def profit(
    orders: Iterable[Mapping[str, Any]],
    records: Iterable[Mapping[str, Any]],
    group_by: Sequence[str],
    date_field: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Group rows, per-currency totals, and how many orders the figures do and don't cover."""
    by_id = {order.get("ID"): order for order in orders}
    dimensions = [*group_by, "currency"]
    groups, totals = Totals(), Totals()
    settled, seen = 0, set()
    for record in records:
        order_id = record.get("OrderID")
        order = by_id.get(order_id)
        # An order without a profit figure is counted as missing, never as zero profit.
        if order is None or order_id in seen or money(record.get("ProfitLoss")) is None:
            continue
        seen.add(order_id)
        settled += bool(record.get("SettlementDataAvailable"))
        currency = codes.label(codes.CURRENCIES, record.get("CurrencyCode"))
        amounts = {
            "grand_total": order.get("GrandTotal"),
            **{name: record.get(field) for name, field in PROFIT_FIELDS.items()},
        }
        distinct = {"orders": order_id}
        totals.add((currency,), amounts, distinct)
        if "sku" not in group_by:
            key = tuple(_order_dimension(order, name, date_field) for name in group_by)
            groups.add((*key, currency), amounts, distinct)
            continue
        for item in record.get("OrderItems") or []:
            key = tuple(
                item.get("ProductID") if name == "sku" else _order_dimension(order, name, date_field)
                for name in group_by
            )
            line = {name: item.get(field) for name, field in PROFIT_ITEM_FIELDS.items()}
            groups.add((*key, currency), line, distinct)
    summary = totals.rows(["currency"])
    rows = groups.rows(dimensions)
    for row in [*summary, *(rows if "sku" not in group_by else [])]:
        row["profit_margin_pct"] = _ratio(row["profit"], row["grand_total"], 100)
    coverage = {
        "orders_matched": len(by_id),
        "orders_with_profit": len(seen),
        "orders_without_profit": len(by_id) - len(seen),
        "orders_settled": settled,
    }
    return _sorted(rows, dimensions, "profit"), summary, coverage


def returns(
    rmas: Iterable[Mapping[str, Any]], group_by: Sequence[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``sku`` or ``return_reason`` in ``group_by`` switches to item quantities; refunds are per return."""
    per_item = bool({"sku", "return_reason"} & set(group_by))
    groups, totals = Totals(), Totals()
    for rma in rmas:
        items = rma.get("Items") or []

        def value(name: str, item: Mapping[str, Any] | None = None, rma: Mapping[str, Any] = rma) -> Any:
            if name in PERIODS:
                return period(rma.get("CreatedOn"), name)
            if name == "sku":
                return (item or {}).get("SKU")
            if name == "return_reason":
                return (item or {}).get("ReasonName")
            if name == "channel":
                return codes.label(codes.CHANNELS, rma.get("OrderSource"))
            if name == "company":
                return rma.get("Company")
            return codes.label(codes.RMA_STATUSES, rma.get("RMAStatusCode"))

        distinct = {"returns": rma.get("ID")}
        amounts = {
            "qty_returned": sum(item.get("QtyReturned") or 0 for item in items),
            "qty_received": sum(item.get("QtyReceived") or 0 for item in items),
            "total_refunded": rma.get("TotalRefunded"),
        }
        totals.add((), amounts, distinct)
        if per_item:
            for item in items:
                quantities = {"qty_returned": item.get("QtyReturned"), "qty_received": item.get("QtyReceived")}
                groups.add(tuple(value(name, item) for name in group_by), quantities, distinct)
        else:
            groups.add(tuple(value(name) for name in group_by), amounts, distinct)
    return _sorted(groups.rows(group_by), group_by, "qty_returned"), totals.rows([])


def stock_health(
    records: Iterable[Mapping[str, Any]], report: str, days: int
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Rows for one stock question, and totals over everything that was read.

    Kits and shadows are left out: their stock belongs to their components or parent product, so
    counting them would count the same units twice.
    """
    rows = []
    totals = {"physical_qty": ZERO, "stock_value": ZERO}
    counts = {"products": 0, "out_of_stock_selling": 0, "kits_and_shadows_excluded": 0, "products_without_cost": 0}
    for record in records:
        if record.get("IsKit") or record.get("ShadowOf"):
            counts["kits_and_shadows_excluded"] += 1
            continue
        stock = shape.stock_row(record, shape.INVENTORY)
        units = max(stock["physical_qty"] or 0, 0)
        cost = money(stock["average_cost"]) or money(stock["site_cost"])
        stock["stock_value"] = _number(units * cost) if cost is not None else None
        counts["products"] += 1
        counts["products_without_cost"] += bool(units and cost is None)
        totals["physical_qty"] += units
        totals["stock_value"] += units * (cost or ZERO)
        cover = stock["days_of_cover"]
        counts["out_of_stock_selling"] += cover == 0
        if report == "low_stock" and cover is not None and cover <= days:
            rows.append(stock)
        elif report == "slow_moving" and units and (cover is None or cover > days):
            rows.append(stock)
    if report == "low_stock":
        rows.sort(key=lambda row: (row["days_of_cover"], -(row["qty_sold_30d"] or 0)))
    else:
        rows.sort(key=lambda row: -(row["stock_value"] or 0))
    return rows, {**counts, **{name: _number(value) for name, value in totals.items()}, "matching_products": len(rows)}


def dates_seen(records: Iterable[Mapping[str, Any]], field: str) -> tuple[str | None, str | None]:
    days = sorted(day for record in records if (day := _day(record.get(field))))
    return (days[0].isoformat(), days[-1].isoformat()) if days else (None, None)
