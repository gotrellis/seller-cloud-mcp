"""The MCP tools. Every one is a read.

Every list and summary answers ``{"data": [flat rows], ...}``, with the counts and warnings that say how far the
rows can be trusted beside them.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from seller_cloud_mcp import codes, reports, shape
from seller_cloud_mcp.client import Records, SellercloudClient, SellercloudError, gather
from seller_cloud_mcp.config import ConfigError, Settings

INSTRUCTIONS = """\
Read-only access to a Sellercloud account: orders, profit and loss, inventory, products, purchase orders,
vendors, returns and warehouses.

- For totals, trends or rankings use the summary tools (sellercloud_get_sales_summary,
  sellercloud_get_profit_summary, sellercloud_get_returns_summary, sellercloud_get_stock_report). They read every
  matching record. Do not add up rows from a list tool: a list may hold only part of the matches.
- Dates are YYYY-MM-DD, inclusive, in the Sellercloud server's time zone.
- Amounts are in each row's currency. Never add amounts in different currencies together.
- Sales and profit summaries leave out canceled, void, quote and shopping-cart orders.
- If an answer has warnings, pass them on to the user.
- Get company, warehouse and vendor ids from the matching list tools.
"""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

_client: SellercloudClient | None = None


def get_client() -> SellercloudClient:
    """Created on first use, so listing the tools needs no credentials."""
    global _client
    if _client is None:
        _client = SellercloudClient(Settings.from_env())
    return _client


@asynccontextmanager
async def _lifespan(_: FastMCP) -> AsyncIterator[None]:
    global _client
    try:
        yield
    finally:
        client, _client = _client, None
        if client is not None:
            await client.aclose()


mcp = FastMCP("sellercloud", instructions=INSTRUCTIONS, lifespan=_lifespan, mask_error_details=True)


def tool(function: Callable[..., Awaitable[dict[str, Any]]]) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Register a read tool as ``sellercloud_<name>`` and turn expected failures into tool errors."""

    @functools.wraps(function)
    async def wrapped(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await function(*args, **kwargs)
        except (SellercloudError, ConfigError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    description = inspect.cleandoc(function.__doc__ or "")
    mcp.tool(wrapped, name=f"sellercloud_{function.__name__}", description=description, annotations=READ_ONLY)
    return wrapped


Limit = Annotated[int, Field(ge=1, le=2000, description="Most rows to return. Each 50 rows is one API call.")]
Offset = Annotated[int, Field(ge=0, description="Rows to skip, to continue an earlier list.")]
DateFrom = Annotated[date | None, Field(description="First day, YYYY-MM-DD.")]
DateTo = Annotated[date | None, Field(description="Last day, YYYY-MM-DD, inclusive.")]
CompanyIds = Annotated[list[int] | None, Field(description="Company ids, from sellercloud_list_companies.")]
WarehouseIds = Annotated[list[int] | None, Field(description="Warehouse ids, from sellercloud_list_warehouses.")]
VendorIds = Annotated[list[int] | None, Field(description="Vendor ids, from sellercloud_list_vendors.")]
Channels = Annotated[
    list[str] | None,
    Field(description="Sales channel names, e.g. Amazon, FBA, eBayOrder, Walmart_Marketplace, Website, Wholesale."),
]
OrderStatuses = Annotated[list[str] | None, Field(description=f"Any of: {', '.join(codes.ORDER_STATUSES.values())}.")]
Keyword = Annotated[str | None, Field(description="Sellercloud's global search over these records.")]
MaxRecords = Annotated[
    int,
    Field(ge=1, le=20000, description="Refuse, rather than return partial totals, above this many matching records."),
]


def _start(day: date | None) -> str | None:
    return day.strftime("%m/%d/%Y 00:00:00") if day else None


def _end(day: date | None) -> str | None:
    return day.strftime("%m/%d/%Y 23:59:59") if day else None


def _check_range(first: date | None, last: date | None) -> None:
    if first and last and first > last:
        raise ValueError(f"The start date {first} is after the end date {last}.")


def _listing(records: Records, rows: list[dict[str, Any]], offset: int) -> dict[str, Any]:
    returned = len(records.items)
    answer: dict[str, Any] = {
        "data": rows,
        "total_matching": records.total,
        "returned": returned,
        "has_more": offset + returned < records.total,
    }
    if not records.complete:
        answer["warnings"] = ["Sellercloud returned fewer records than it counted. Some may be missing."]
    return answer


def _summary_warnings(records: Records, first: date, last: date, field: str) -> list[str]:
    warnings = []
    if not records.complete:
        warnings.append(
            f"Sellercloud counted {records.total:,} records but returned {len(records.items):,}. Totals may be low."
        )
    seen_first, seen_last = reports.dates_seen(records.items, field)
    slack = timedelta(days=1)  # the server's time zone may differ from the one the dates are shown in
    if seen_first and seen_last:
        if date.fromisoformat(seen_first) < first - slack or date.fromisoformat(seen_last) > last + slack:
            warnings.append(
                f"Records dated {seen_first} to {seen_last} came back, outside the dates asked for. "
                "Sellercloud may have ignored the date filter, so don't rely on these totals."
            )
    return warnings


def _order_filters(
    *,
    date_from: date | None,
    date_to: date | None,
    ship_date_from: date | None = None,
    ship_date_to: date | None = None,
    order_statuses: list[str] | None = None,
    channels: list[str] | None = None,
    company_ids: list[int] | None = None,
    warehouse_ids: list[int] | None = None,
    sku: str | None = None,
) -> dict[str, Any]:
    _check_range(date_from, date_to)
    _check_range(ship_date_from, ship_date_to)
    return {
        "model.orderFromDate": _start(date_from),
        "model.orderToDate": _end(date_to),
        "model.shipFromDate": _start(ship_date_from),
        "model.shipToDate": _end(ship_date_to),
        "model.orderStatus": codes.resolve(codes.ORDER_STATUSES, order_statuses, "order status"),
        "model.channel": codes.resolve(codes.CHANNELS, channels, "channel"),
        "model.companyID": company_ids,
        "model.warehouseID": warehouse_ids,
        "model.sKU": sku,
        # Oldest first, so an order placed while the pages are read lands at the end.
        "model.orderBy": 0,
        "model.isAscending": "true",
    }


# -- orders ---------------------------------------------------------------------------------------


@tool
async def list_orders(
    date_from: DateFrom = None,
    date_to: DateTo = None,
    ship_date_from: DateFrom = None,
    ship_date_to: DateTo = None,
    order_statuses: OrderStatuses = None,
    shipping_status: Annotated[
        Literal["Unknown", "Unshipped", "PartiallyShipped", "FullyShipped", "ReadyForPickup"] | None,
        Field(description="Shipping status of the order."),
    ] = None,
    payment_statuses: Annotated[
        list[str] | None, Field(description=f"Any of: {', '.join(codes.PAYMENT_STATUSES.values())}.")
    ] = None,
    channels: Channels = None,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    sku: Annotated[str | None, Field(description="Only orders containing this SKU.")] = None,
    order_ids: Annotated[list[int] | None, Field(description="Sellercloud order ids.")] = None,
    channel_order_ids: Annotated[
        list[str] | None, Field(description="The sales channel's own order ids, e.g. Amazon order numbers.")
    ] = None,
    keyword: Keyword = None,
    newest_first: Annotated[bool, Field(description="Order by order date, newest first.")] = True,
    include_items: Annotated[bool, Field(description="Add each order's line items under `items`.")] = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List sales orders, one row per order: channel, company, dates, statuses, totals, carrier and tracking.

    Dates filter by order date; the ship dates filter by ship date. Use it to look up or inspect orders, such as
    unshipped ones. For sales totals or trends use sellercloud_get_sales_summary.
    """
    params = _order_filters(
        date_from=date_from,
        date_to=date_to,
        ship_date_from=ship_date_from,
        ship_date_to=ship_date_to,
        order_statuses=order_statuses,
        channels=channels,
        company_ids=company_ids,
        warehouse_ids=warehouse_ids,
        sku=sku,
    )
    shipping = codes.resolve(codes.ORDER_SHIPPING_STATUSES, [shipping_status] if shipping_status else None, "status")
    params |= {
        "model.shippingStatus": shipping[0] if shipping else None,
        "model.paymentStatus": codes.resolve(codes.PAYMENT_STATUSES, payment_statuses, "payment status"),
        "model.orderIDs": order_ids,
        "model.orderSourceOrderIDList": channel_order_ids,
        "model.keyword": keyword,
        "model.orderBy": 1,
        "model.isAscending": "false" if newest_first else "true",
    }
    records = await get_client().fetch("/Orders", params, limit=limit, offset=offset)
    rows = []
    for order in records.items:
        row = shape.row(order, shape.ORDER)
        if include_items:
            row["items"] = [shape.row(item, shape.ORDER_LIST_ITEM) for item in order.get("Items") or []]
        rows.append(row)
    return _listing(records, rows, offset)


@tool
async def get_order(
    order_id: Annotated[int, Field(description="Sellercloud order id (not the channel's order number).")],
) -> dict[str, Any]:
    """Get one sales order in full: statuses, line items, totals, payments, shipping and packages.

    To find an order by its Amazon, eBay or other channel number, use sellercloud_list_orders with
    channel_order_ids. For its costs and profit use sellercloud_get_order_profit.
    """
    order = await get_client().get(f"/Orders/{order_id}")
    address = order.get("ShippingAddress") or {}
    return {
        "order_id": order.get("OrderID"),
        **shape.row(order.get("OrderDetails"), shape.ORDER_DETAILS),
        **shape.row(order.get("Statuses"), shape.ORDER_DETAIL_STATUSES),
        "ship_to_state": address.get("StateCode"),
        "ship_to_country": address.get("CountryCode"),
        "totals": shape.row(order.get("TotalInfo"), shape.ORDER_TOTALS),
        "payments": shape.row(order.get("PaymentOptions"), shape.ORDER_PAYMENTS),
        "shipping": shape.row(order.get("ShippingDetails"), shape.ORDER_SHIPPING),
        "items": [shape.row(item, shape.ORDER_ITEM) for item in order.get("OrderItems") or []],
        "packages": [shape.row(package, shape.PACKAGE) for package in order.get("OrderPackages") or []],
    }


@tool
async def get_order_profit(
    order_ids: Annotated[list[int], Field(min_length=1, max_length=500, description="Sellercloud order ids.")],
) -> dict[str, Any]:
    """Get profit and loss for specific orders, one row per order: item cost, commission, fees, shipping, profit.

    `profit` is in the order's currency, `profit_usd` in US dollars. While `is_settled` is false, the channel's final
    fees are not in yet and the figures are estimates. For profit over a period use sellercloud_get_profit_summary.
    """
    wanted = list(dict.fromkeys(order_ids))
    records = await get_client().profit_and_loss(wanted)
    found = {record.get("OrderID") for record in records}
    return {
        "data": [reports.profit_row(record) for record in records],
        "missing_order_ids": [order_id for order_id in wanted if order_id not in found],
    }


OrderGroup = Literal[
    "day", "week", "month", "channel", "company", "order_status", "shipping_status", "state", "country", "sku"
]
GroupBy = Annotated[
    list[OrderGroup],
    Field(min_length=1, max_length=3, description="One to three dimensions, e.g. ['month', 'channel']."),
]
DateBasis = Annotated[
    Literal["order_date", "ship_date"], Field(description="Which date the period and the day/week/month use.")
]
TopRows = Annotated[int, Field(ge=1, le=2000, description="Most group rows to return.")]
_DATE_FIELDS = {"order_date": "TimeOfOrder", "ship_date": "ShipDate"}


async def _orders_for_summary(
    date_from: date, date_to: date, date_basis: str, max_records: int, order_statuses: list[str] | None, **filters: Any
) -> tuple[Records, list[dict[str, Any]], list[str]]:
    by_ship_date = date_basis == "ship_date"
    params = _order_filters(
        date_from=None if by_ship_date else date_from,
        date_to=None if by_ship_date else date_to,
        ship_date_from=date_from if by_ship_date else None,
        ship_date_to=date_to if by_ship_date else None,
        order_statuses=order_statuses,
        **filters,
    )
    records = await get_client().fetch_all("/Orders", params, maximum=max_records, what="orders", key="ID")
    # Asking for a status by name includes it, even one that is not a sale.
    kept = records.items if order_statuses else [order for order in records.items if reports.is_sale(order)]
    return records, kept, _summary_warnings(records, date_from, date_to, _DATE_FIELDS[date_basis])


def _top(rows: list[dict[str, Any]], limit: int, by_date: bool) -> dict[str, Any]:
    """The first ``limit`` groups: the earliest periods, or otherwise the largest."""
    answer: dict[str, Any] = {"data": rows[:limit], "groups": len(rows)}
    if len(rows) > limit:
        which = "earliest" if by_date else "largest"
        answer["groups_note"] = f"Only the {which} {limit:,} of {len(rows):,} groups are listed. Totals cover them all."
    return answer


def _by_date(group_by: list[Any]) -> bool:
    return any(name in reports.PERIODS for name in group_by)


@tool
async def get_sales_summary(
    date_from: Annotated[date, Field(description="First day, YYYY-MM-DD.")],
    date_to: Annotated[date, Field(description="Last day, YYYY-MM-DD, inclusive.")],
    group_by: GroupBy,
    date_basis: DateBasis = "order_date",
    channels: Channels = None,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    sku: Annotated[str | None, Field(description="Only orders containing this SKU.")] = None,
    order_statuses: OrderStatuses = None,
    limit: TopRows = 500,
    max_records: MaxRecords = 5000,
) -> dict[str, Any]:
    """Total sales for a period, by day, week, month, channel, company, status, ship-to state or country, or SKU.

    Reads every matching order. Each row has orders, units, grand_total (including shipping and tax, before refunds),
    shipping_total, tax_total, discount_total and average_order_value. Grouping by sku gives units and item_sales
    (line totals) instead. Weeks start on Monday. Canceled, void, quote and shopping-cart orders are left out unless
    named in order_statuses. The sku filter picks whole orders, so other SKUs in them are counted too.
    """
    records, orders, warnings = await _orders_for_summary(
        date_from,
        date_to,
        date_basis,
        max_records,
        order_statuses,
        channels=channels,
        company_ids=company_ids,
        warehouse_ids=warehouse_ids,
        sku=sku,
    )
    rows, totals = reports.sales(orders, group_by, _DATE_FIELDS[date_basis])
    return {
        **_top(rows, limit, _by_date(group_by)),
        "totals": totals,
        "orders_counted": len(orders),
        "orders_excluded": len(records.items) - len(orders),
        "warnings": warnings,
    }


@tool
async def get_profit_summary(
    date_from: Annotated[date, Field(description="First day, YYYY-MM-DD.")],
    date_to: Annotated[date, Field(description="Last day, YYYY-MM-DD, inclusive.")],
    group_by: GroupBy,
    date_basis: DateBasis = "order_date",
    channels: Channels = None,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    sku: Annotated[str | None, Field(description="Only orders containing this SKU.")] = None,
    order_statuses: OrderStatuses = None,
    limit: TopRows = 500,
    max_records: MaxRecords = 2000,
) -> dict[str, Any]:
    """Total profit for a period from Sellercloud's own profit and loss, by the same groups as the sales summary.

    Each row has orders, grand_total, item_cost, commission, fees, shipping_cost, total_cost, profit, profit_usd and
    profit_margin_pct (profit over grand_total). Grouping by sku gives units, refunds, commission, transaction_fee,
    total_cost and profit instead. `coverage` counts orders with no profit figure, which are left out of the amounts,
    and orders that are settled; the rest are estimates until the channel's final fees arrive.
    """
    _, orders, warnings = await _orders_for_summary(
        date_from,
        date_to,
        date_basis,
        max_records,
        order_statuses,
        channels=channels,
        company_ids=company_ids,
        warehouse_ids=warehouse_ids,
        sku=sku,
    )
    results = await get_client().profit_and_loss([order["ID"] for order in orders])
    rows, totals, coverage = reports.profit(orders, results, group_by, _DATE_FIELDS[date_basis])
    if coverage["orders_without_profit"]:
        warnings.append(
            f"{coverage['orders_without_profit']:,} of {coverage['orders_matched']:,} orders have no profit figure "
            "and are left out."
        )
    return {**_top(rows, limit, _by_date(group_by)), "totals": totals, "coverage": coverage, "warnings": warnings}


# -- products and inventory -----------------------------------------------------------------------


@tool
async def list_products(
    sku: Annotated[str | None, Field(description="One SKU, or several separated by commas.")] = None,
    keyword: Keyword = None,
    active: Annotated[bool | None, Field(description="Only active (true) or inactive (false) products.")] = None,
    company_ids: CompanyIds = None,
    vendor_ids: VendorIds = None,
    brand_ids: Annotated[list[int] | None, Field(description="Sellercloud brand ids.")] = None,
    upc: Annotated[str | None, Field(description="UPC.")] = None,
    created_from: DateFrom = None,
    created_to: DateTo = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List catalog products, one row per SKU: name, brand, prices, costs, enabled channels, stock and units sold.

    Use it for product and pricing questions. For stock questions use sellercloud_list_inventory, and for each
    channel's price use sellercloud_get_product_prices.
    """
    _check_range(created_from, created_to)
    params = {
        "model.sKU": sku,
        "model.keyword": keyword,
        "model.activeStatus": None if active is None else int(active),
        "model.companyID": company_ids,
        "model.vendorID": vendor_ids,
        "model.brandIds": brand_ids,
        "model.uPC": upc,
        "model.dateCreatedFrom": _start(created_from),
        "model.dateCreatedTo": _end(created_to),
    }
    records = await get_client().fetch("/Catalog", params, limit=limit, offset=offset)
    return _listing(records, [shape.stock_row(item, shape.PRODUCT) for item in records.items], offset)


@tool
async def get_product_prices(
    skus: Annotated[list[str], Field(min_length=1, max_length=50, description="Exact SKUs.")],
) -> dict[str, Any]:
    """Get each SKU's price on every sales channel, one row per SKU and channel, with its site and stop-loss price."""
    client = get_client()
    skus = list(dict.fromkeys(skus))
    answers = await gather(*(client.get("/Catalog/Prices", {"productID": sku}) for sku in skus))
    rows = []
    for sku, prices in zip(skus, answers, strict=True):
        shared = {"sku": sku, "site_price": prices.get("SitePrice"), "stop_loss_price": prices.get("StopLossPrice")}
        channels = [shape.row(price, shape.CHANNEL_PRICE) for price in prices.get("ChannelsPrices") or []]
        rows += [{**shared, **channel} for channel in channels or [shape.row(None, shape.CHANNEL_PRICE)]]
    return {"data": rows}


def _inventory_filters(
    company_ids: list[int] | None,
    warehouse_ids: list[int] | None,
    vendor_ids: list[int] | None,
    brand_ids: list[int] | None,
) -> dict[str, Any]:
    return {
        "model.companyID": company_ids,
        "model.warehouse": warehouse_ids,
        "model.vendorID": vendor_ids,
        "model.brandIds": brand_ids,
    }


BrandIds = Annotated[list[int] | None, Field(description="Sellercloud brand ids.")]


@tool
async def list_inventory(
    sku: Annotated[str | None, Field(description="One SKU, or several separated by commas.")] = None,
    keyword: Keyword = None,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    vendor_ids: VendorIds = None,
    brand_ids: BrandIds = None,
    physical_qty_from: Annotated[int | None, Field(description="Smallest physical quantity.")] = None,
    physical_qty_to: Annotated[int | None, Field(description="Largest physical quantity.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List current stock, one row per SKU: available, physical, reserved, on order, FBA, units sold and costs.

    `days_of_cover` is available stock divided by the last 30 days' daily sales, null when nothing sold. Quantities
    are across warehouses; use sellercloud_get_inventory_by_warehouse to split them. To find what is running low or
    not selling, use sellercloud_get_stock_report.
    """
    params = {
        "model.inventoryID": sku,
        "model.keyword": keyword,
        "model.physicalQtyFrom": physical_qty_from,
        "model.physicalQtyTo": physical_qty_to,
        **_inventory_filters(company_ids, warehouse_ids, vendor_ids, brand_ids),
    }
    records = await get_client().fetch("/Inventory", params, limit=limit, offset=offset)
    return _listing(records, [shape.stock_row(item, shape.INVENTORY) for item in records.items], offset)


@tool
async def get_inventory_by_warehouse(
    skus: Annotated[list[str], Field(min_length=1, max_length=50, description="Exact SKUs.")],
) -> dict[str, Any]:
    """Get available and physical stock per warehouse, one row per SKU and warehouse."""
    client = get_client()
    skus = list(dict.fromkeys(skus))
    warehouses, *answers = await gather(
        client.fetch("/Warehouses", {}, limit=1000),
        *(client.get("/Inventory/Warehouses", {"productID": sku}) for sku in skus),
    )
    names = {warehouse.get("ID"): warehouse.get("Name") for warehouse in warehouses.items}
    rows = []
    for sku, stock in zip(skus, answers, strict=True):
        for record in stock or []:
            row = shape.row(record, shape.WAREHOUSE_STOCK)
            rows.append({**row, "sku": row["sku"] or sku, "warehouse": names.get(row["warehouse_id"])})
    return {"data": rows}


@tool
async def get_stock_report(
    report: Annotated[
        Literal["low_stock", "slow_moving", "totals"],
        Field(
            description="low_stock: selling products with `days` of cover or less. slow_moving: products in stock with "
            "more than `days` of cover or no sales in 30 days. totals: only the overall figures."
        ),
    ],
    days: Annotated[int, Field(ge=0, le=3650, description="Days of cover to compare against.")] = 30,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    vendor_ids: VendorIds = None,
    brand_ids: BrandIds = None,
    limit: Annotated[int, Field(ge=1, le=2000, description="Most product rows to return.")] = 100,
    max_records: MaxRecords = 5000,
) -> dict[str, Any]:
    """Find what to reorder or what is tying up cash, and total the stock's units and value.

    Reads every matching product. low_stock lists the fewest days of cover first; slow_moving the highest stock value
    first. Stock value is physical quantity at average cost, or site cost when there is no average. Kits and shadow
    SKUs are left out, because their stock belongs to other products. Incoming purchase orders are in `on_order_qty`
    and are not counted as cover.
    """
    params = _inventory_filters(company_ids, warehouse_ids, vendor_ids, brand_ids)
    records = await get_client().fetch_all("/Inventory", params, maximum=max_records, what="products", key="ID")
    rows, totals = reports.stock_health(records.items, report, days)
    warnings = []
    if not records.complete:
        warnings.append("Sellercloud returned fewer products than it counted. Totals may be low.")
    if totals["products_without_cost"]:
        warnings.append(f"{totals['products_without_cost']:,} products in stock have no cost, so stock value is low.")
    return {"data": rows[:limit], "totals": totals, "warnings": warnings}


# -- purchasing -----------------------------------------------------------------------------------


def _is_overdue(row: dict[str, Any], today: date) -> bool:
    expected = str(row["expected_delivery_date"] or "")[:10]
    return (
        bool(expected)
        and expected < today.isoformat()
        and row["po_status"] in ("Ordered", "Pending")
        and row["receiving_status"] != "FullyReceived"
    )


@tool
async def list_purchase_orders(
    created_from: DateFrom = None,
    created_to: DateTo = None,
    received_from: DateFrom = None,
    received_to: DateTo = None,
    po_statuses: Annotated[
        list[str] | None, Field(description=f"Any of: {', '.join(codes.PO_STATUSES.values())}.")
    ] = None,
    receiving_statuses: Annotated[
        list[str] | None, Field(description="Any of: None, PartiallyReceived, FullyReceived.")
    ] = None,
    company_ids: CompanyIds = None,
    warehouse_ids: WarehouseIds = None,
    po_ids: Annotated[list[int] | None, Field(description="Purchase order ids.")] = None,
    keyword: Keyword = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List purchase orders to vendors, one row per PO: vendor, statuses, dates, units, totals and balance due.

    `is_overdue` marks an ordered or pending PO that is past its expected delivery date and not fully received. The
    API can't filter by vendor, so match `vendor_id` in the rows. Use sellercloud_get_purchase_order for line items.
    """
    _check_range(created_from, created_to)
    _check_range(received_from, received_to)
    params = {
        "model.createDateFrom": _start(created_from),
        "model.createDateTo": _end(created_to),
        "model.receiveDateFrom": _start(received_from),
        "model.receiveDateTo": _end(received_to),
        "model.pOStatuses": codes.resolve(codes.PO_STATUSES, po_statuses, "purchase order status"),
        "model.receivedStatuses": codes.resolve(codes.PO_RECEIVING_STATUSES, receiving_statuses, "receiving status"),
        "model.companyIDList": company_ids,
        "model.receiveWarehouseID": warehouse_ids,
        "model.pOIds": po_ids,
        "model.keyword": keyword,
    }
    records = await get_client().fetch("/PurchaseOrders", params, limit=limit, offset=offset)
    rows = [shape.row(record, shape.PURCHASE_ORDER) for record in records.items]
    today = date.today()
    return _listing(records, [{**row, "is_overdue": _is_overdue(row, today)} for row in rows], offset)


@tool
async def get_purchase_order(
    po_id: Annotated[int, Field(description="Purchase order id.")],
) -> dict[str, Any]:
    """Get one purchase order with its line items: quantities ordered and received, unit prices and totals."""
    order = await get_client().get(f"/PurchaseOrders/{po_id}")
    return {
        **shape.row(order.get("Purchase"), shape.PO_DETAILS),
        **shape.row(order.get("Statuses"), shape.PO_DETAIL_STATUSES),
        "totals": shape.row(order.get("TotalInfo"), shape.PO_TOTALS),
        "items": [shape.row(item, shape.PO_ITEM) for item in order.get("Items") or []],
    }


@tool
async def list_vendors(
    names: Annotated[list[str] | None, Field(description="Vendor names.")] = None,
    limit: Limit = 200,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List vendors (suppliers), one row each, with the vendor_id other tools use."""
    records = await get_client().fetch("/Vendors", {"model.names": names}, limit=limit, offset=offset)
    return _listing(records, [shape.row(record, shape.VENDOR) for record in records.items], offset)


@tool
async def list_vendor_products(
    vendor_id: Annotated[int, Field(description="Vendor id, from sellercloud_list_vendors.")],
    sku: Annotated[str | None, Field(description="Your SKU.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List what one vendor supplies, one row per SKU: vendor SKU, price, case pack and availability."""
    records = await get_client().fetch(
        f"/Vendors/{vendor_id}/products", {"model.productSKU": sku}, limit=limit, offset=offset
    )
    return _listing(records, [shape.row(record, shape.VENDOR_PRODUCT) for record in records.items], offset)


@tool
async def list_shipping_containers(
    vendor_ids: VendorIds = None,
    po_ids: Annotated[list[int] | None, Field(description="Purchase order ids.")] = None,
    skus: Annotated[list[str] | None, Field(description="Containers holding any of these SKUs.")] = None,
    warehouse_ids: WarehouseIds = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List inbound shipping containers, one row each: status, vessel, port, arrival dates, units and cost."""
    params = {
        "model.vendorIds": vendor_ids,
        "model.poIds": po_ids,
        "model.productIds": skus,
        "model.warehouseIds": warehouse_ids,
    }
    records = await get_client().fetch("/ShippingContainers", params, limit=limit, offset=offset)
    return _listing(records, [shape.row(record, shape.CONTAINER) for record in records.items], offset)


# -- returns --------------------------------------------------------------------------------------

RmaStatuses = Annotated[list[str] | None, Field(description="Any of: Open, OnHold, Processing, Closed.")]


def _return_filters(
    created_from: date | None,
    created_to: date | None,
    rma_statuses: list[str] | None,
    channels: list[str] | None,
    company_ids: list[int] | None,
    skus: list[str] | None,
) -> dict[str, Any]:
    _check_range(created_from, created_to)
    return {
        "model.dateFrom": _start(created_from),
        "model.dateTo": _end(created_to),
        "model.rmaStatuses": codes.resolve(codes.RMA_STATUSES, rma_statuses, "return status"),
        "model.orderSources": codes.resolve(codes.CHANNELS, channels, "channel"),
        "model.companyIDList": company_ids,
        "model.productID": skus,
    }


@tool
async def list_returns(
    created_from: DateFrom = None,
    created_to: DateTo = None,
    rma_statuses: RmaStatuses = None,
    channels: Channels = None,
    company_ids: CompanyIds = None,
    skus: Annotated[list[str] | None, Field(description="Returns containing any of these SKUs.")] = None,
    order_ids: Annotated[list[int] | None, Field(description="Sellercloud order ids.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List returns (RMAs), one row each: order, channel, status, dates, refund, and items with reason and quantity.

    For return totals or top reasons use sellercloud_get_returns_summary.
    """
    params = {
        **_return_filters(created_from, created_to, rma_statuses, channels, company_ids, skus),
        "model.orderIDs": order_ids,
    }
    records = await get_client().fetch("/Rma", params, limit=limit, offset=offset)
    rows = [
        {
            **shape.row(record, shape.RETURN),
            "items": [shape.row(item, shape.RETURN_ITEM) for item in record.get("Items") or []],
        }
        for record in records.items
    ]
    return _listing(records, rows, offset)


@tool
async def get_returns_summary(
    created_from: Annotated[date, Field(description="First day returns were created, YYYY-MM-DD.")],
    created_to: Annotated[date, Field(description="Last day returns were created, YYYY-MM-DD, inclusive.")],
    group_by: Annotated[
        list[Literal["day", "week", "month", "channel", "company", "rma_status", "sku", "return_reason"]],
        Field(min_length=1, max_length=3, description="One to three dimensions, e.g. ['return_reason']."),
    ],
    channels: Channels = None,
    company_ids: CompanyIds = None,
    skus: Annotated[list[str] | None, Field(description="Returns containing any of these SKUs.")] = None,
    limit: TopRows = 500,
    max_records: MaxRecords = 5000,
) -> dict[str, Any]:
    """Total returns for a period by day, week, month, channel, company, status, SKU or reason.

    Reads every matching return. Rows have returns, qty_returned, qty_received and total_refunded. Refunds are recorded
    per return, not per item, so they are missing from rows grouped by sku or return_reason. `total_refunded` adds the
    amounts as Sellercloud gives them, without a currency; take care if the account sells in several.
    """
    params = _return_filters(created_from, created_to, None, channels, company_ids, skus)
    records = await get_client().fetch_all("/Rma", params, maximum=max_records, what="returns", key="ID")
    rows, totals = reports.returns(records.items, group_by)
    return {
        **_top(rows, limit, _by_date(group_by)),
        "totals": totals,
        "warnings": _summary_warnings(records, created_from, created_to, "CreatedOn"),
    }


# -- warehouses, companies and saved views --------------------------------------------------------


@tool
async def list_warehouses(limit: Limit = 200, offset: Offset = 0) -> dict[str, Any]:
    """List warehouses, one row each: name, type (Normal, FBA, WFS, DropShip, ...) and whether stock is sellable."""
    records = await get_client().fetch("/Warehouses", {}, limit=limit, offset=offset)
    return _listing(records, [shape.row(record, shape.WAREHOUSE) for record in records.items], offset)


@tool
async def list_warehouse_transfers(
    statuses: Annotated[
        list[str] | None, Field(description=f"Any of: {', '.join(codes.TRANSFER_STATUSES.values())}.")
    ] = None,
    from_warehouse_id: Annotated[int | None, Field(description="Warehouse the stock leaves.")] = None,
    to_warehouse_id: Annotated[int | None, Field(description="Warehouse the stock goes to.")] = None,
    company_ids: CompanyIds = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """List stock transfers between warehouses, one row each: status, warehouses and dates."""
    params = {
        "model.statuses": codes.resolve(codes.TRANSFER_STATUSES, statuses, "transfer status"),
        "model.fromWarehouseId": from_warehouse_id,
        "model.toWarehouseId": to_warehouse_id,
        "model.companyIds": company_ids,
    }
    records = await get_client().fetch("/WarehouseInventoryTransfers", params, limit=limit, offset=offset)
    return _listing(records, [shape.row(record, shape.TRANSFER) for record in records.items], offset)


@tool
async def list_companies(limit: Limit = 200, offset: Offset = 0) -> dict[str, Any]:
    """List the companies (stores or business units) in the account, one row each, with their enabled channels."""
    records = await get_client().fetch("/Companies", {}, limit=limit, offset=offset)
    return _listing(records, [shape.row(record, shape.COMPANY) for record in records.items], offset)


ViewKind = Annotated[Literal["orders", "products", "inventory"], Field(description="What the saved view lists.")]
_VIEWS = {"orders": "/Orders", "products": "/Catalog", "inventory": "/Inventory"}


@tool
async def list_saved_views(kind: ViewKind) -> dict[str, Any]:
    """List the filters this employee has saved in Sellercloud, to read with sellercloud_get_saved_view."""
    views = await get_client().get(f"{_VIEWS[kind]}/Views")
    return {"data": [shape.row(view, shape.SAVED_VIEW) for view in views or []]}


@tool
async def get_saved_view(
    kind: ViewKind,
    view_id: Annotated[int, Field(description="View id, from sellercloud_list_saved_views.")],
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """Get the orders, products or stock a saved Sellercloud view shows, filtered exactly as it is in Sellercloud."""
    records = await get_client().fetch(
        f"{_VIEWS[kind]}/GetAllByView", {"viewID": view_id}, limit=limit, offset=offset, prefix=""
    )
    if kind == "orders":
        rows = [shape.row(record, shape.ORDER) for record in records.items]
    else:
        fields = shape.PRODUCT if kind == "products" else shape.INVENTORY
        rows = [shape.stock_row(record, fields) for record in records.items]
    return _listing(records, rows, offset)


def main() -> None:
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
