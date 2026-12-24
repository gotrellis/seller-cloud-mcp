from __future__ import annotations

import json

import pytest
from conftest import order, profit
from fastmcp.exceptions import ToolError

from seller_cloud_mcp.reports import money, period

NOVEMBER = {"date_from": "2026-11-01", "date_to": "2026-11-30"}


@pytest.mark.parametrize(
    ("text", "value"),
    [("12", 12), ("-1,234.50", -1234.5), ("$5.25", 5.25), ("(5.00)", -5), ("", None), (None, None), ("n/a", None)],
)
def test_money(text, value):
    assert money(text) == value


def test_weeks_start_on_monday():
    assert period("2026-11-08T23:00:00", "week") == "2026-11-02"
    assert period("0001-01-01T00:00:00", "day") is None


def test_order_filters_reach_the_api(api, call):
    api.collections["/Orders"] = []
    call("list_orders", **NOVEMBER, channels=["amazon", "Walmart Marketplace"], order_statuses=["InProcess"])
    params = api.requests[0].url.params
    assert params["model.orderFromDate"] == "11/01/2026 00:00:00"
    assert params["model.orderToDate"] == "11/30/2026 23:59:59"
    assert params.get_list("model.channel") == ["4", "50"]
    assert params["model.orderStatus"] == "2"


def test_an_unknown_filter_name_is_refused_not_ignored(api, call):
    with pytest.raises(ToolError, match="Unknown channel 'Amazn'"):
        call("list_orders", channels=["Amazn"])
    assert api.requests == []


def test_dates_the_wrong_way_round_are_refused(call):
    with pytest.raises(ToolError, match="after the end date"):
        call("list_orders", date_from="2026-12-01", date_to="2026-11-01")


def test_customer_details_are_not_returned(api, call):
    address = {"StateCode": "NY", "CountryCode": "US", "StreetLine1": "1 Main St", "PhoneNumber": "555"}
    api.collections["/Orders"] = [order(1, ShippingAddress=address)]
    api.objects["/Orders/1"] = {
        "OrderID": 1,
        "OrderDetails": {"CustomerEmail": "jane@example.com", "OrderSource": 4},
        "ShippingAddress": address,
        "OrderItems": [{"ProductID": "SKU-1", "Qty": 2}],
    }
    listed = call("list_orders", include_items=True)
    one = call("get_order", order_id=1)
    assert listed["data"][0]["ship_to_state"] == one["ship_to_state"] == "NY"
    assert one["items"][0]["sku"] == "SKU-1"
    for private in ("jane", "Doe", "Main St", "555"):
        assert private not in json.dumps([listed, one])


def test_sales_by_channel_leaves_out_what_was_not_sold(api, call):
    api.collections["/Orders"] = [
        order(1),
        order(2, GrandTotal=50.0),
        order(3, OrderSource=42, GrandTotal=0.1),
        order(4, OrderSource=42, GrandTotal=0.2),
        order(5, StatusCode=-1, GrandTotal=999.0),
        order(6, StatusCode=300, GrandTotal=999.0),
    ]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["channel"])
    amazon, walmart = answer["data"]
    assert (amazon["channel"], amazon["orders"], amazon["units"], amazon["grand_total"]) == ("Amazon", 2, 4, 150)
    assert amazon["average_order_value"] == 75
    assert walmart["grand_total"] == 0.3
    assert answer["totals"][0]["grand_total"] == 150.3
    assert (answer["orders_counted"], answer["orders_excluded"], answer["warnings"]) == (4, 2, [])


def test_asking_for_canceled_orders_counts_them(api, call):
    api.collections["/Orders"] = [order(1, StatusCode=-1)]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["order_status"], order_statuses=["Canceled"])
    assert answer["data"][0]["orders"] == 1


def test_currencies_are_never_added_together(api, call):
    api.collections["/Orders"] = [order(1), order(2, OrderCurrencyCode=4)]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["month"])
    assert {row["currency"]: row["grand_total"] for row in answer["data"]} == {"USD": 100, "CAD": 100}
    assert len(answer["totals"]) == 2


def test_sales_by_sku_use_line_totals(api, call):
    items = [{"ProductID": "A", "Qty": 1, "LineTotal": 20.0}, {"ProductID": "B", "Qty": 3, "LineTotal": 60.0}]
    api.collections["/Orders"] = [order(1, Items=items), order(2, Items=items[:1])]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["sku"])
    assert [(row["sku"], row["orders"], row["units"], row["item_sales"]) for row in answer["data"]] == [
        ("B", 1, 3, 60),
        ("A", 2, 2, 40),
    ]
    assert "grand_total" not in answer["data"][0]


def test_a_trend_is_in_date_order_and_says_when_it_is_cut(api, call):
    api.collections["/Orders"] = [order(1, "2026-11-09", GrandTotal=500.0), order(2, "2026-11-02")]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["week"], limit=1)
    assert [row["week"] for row in answer["data"]] == ["2026-11-02"]
    assert answer["groups"] == 2 and "earliest 1 of 2" in answer["groups_note"]


def test_a_summary_refuses_rather_than_totals_part_of_the_orders(api, call):
    api.collections["/Orders"] = [order(i) for i in range(60)]
    with pytest.raises(ToolError, match="60 orders match, more than the 50"):
        call("get_sales_summary", **NOVEMBER, group_by=["month"], max_records=50)
    assert len(api.requests) == 1


def test_an_order_that_shifts_onto_the_next_page_is_counted_once(api, call):
    rows = [order(i) for i in range(50)]
    api.collections["/Orders"] = [*rows, rows[-1], order(50)]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["month"])
    assert answer["data"][0]["orders"] == 51
    assert "may be low" in answer["warnings"][0]


def test_a_date_filter_the_api_ignored_is_flagged(api, call):
    api.collections["/Orders"] = [order(1, "2025-01-05"), order(2)]
    answer = call("get_sales_summary", **NOVEMBER, group_by=["month"])
    assert "ignored the date filter" in answer["warnings"][0]


def test_profit_summary(api, call):
    api.collections["/Orders"] = [order(1), order(2), order(3), order(4)]
    api.profit = {
        1: profit(1),
        2: profit(2, ProfitLoss="(10.00)", ProfitLossUsd="-10", SettlementDataAvailable=False),
        3: profit(3, ProfitLoss=None),
    }
    answer = call("get_profit_summary", **NOVEMBER, group_by=["channel"])
    row = answer["data"][0]
    assert (row["orders"], row["grand_total"], row["profit"], row["profit_margin_pct"]) == (2, 200, 30, 15)
    assert answer["coverage"] == {
        "orders_matched": 4,
        "orders_with_profit": 2,
        "orders_without_profit": 2,
        "orders_settled": 1,
    }
    assert "2 of 4 orders have no profit figure" in answer["warnings"][0]


def test_profit_by_sku_and_ship_date(api, call):
    api.collections["/Orders"] = [order(1, "2026-10-30", ShipDate="2026-11-03T00:00:00")]
    api.profit = {1: profit(1)}
    answer = call("get_profit_summary", **NOVEMBER, group_by=["day", "sku"], date_basis="ship_date")
    assert answer["data"][0] | {"day": "2026-11-03", "sku": "SKU-1", "units": 2, "profit": 40} == answer["data"][0]
    assert answer["warnings"] == []
    assert "model.shipFromDate" in api.requests[0].url.params
    assert "model.orderFromDate" not in api.requests[0].url.params


def _stock(sku: str, available: int, sold: int, **changes):
    return {
        "ID": sku,
        "InventoryAvailableQty": available,
        "PhysicalQty": available,
        "QtySold30": sold,
        "AverageCost": 2.5,
        **changes,
    }


def test_stock_reports(api, call):
    api.collections["/Inventory"] = [
        _stock("LOW", 10, 30),
        _stock("OUT", 0, 60),
        _stock("FINE", 100, 30),
        _stock("DEAD", 40, 0),
        _stock("NEVER", 0, 0),
        _stock("KIT", 5, 30, IsKit=True),
        _stock("SHADOW", 5, 30, ShadowOf="LOW"),
    ]
    low = call("get_stock_report", report="low_stock")
    assert [(row["sku"], row["days_of_cover"]) for row in low["data"]] == [("OUT", 0), ("LOW", 10)]
    slow = call("get_stock_report", report="slow_moving")
    assert [(row["sku"], row["stock_value"]) for row in slow["data"]] == [("FINE", 250), ("DEAD", 100)]
    totals = call("get_stock_report", report="totals")
    assert totals["data"] == []
    assert totals["totals"] | {"products": 5, "physical_qty": 150, "stock_value": 375} == totals["totals"]
    assert totals["totals"]["kits_and_shadows_excluded"] == 2


def test_a_cost_the_employee_cannot_see_is_missing_not_zero(api, call):
    hidden = _stock("A", 4, 0, AverageCost=None, SiteCost=0, SiteCostVisible=False)
    api.collections["/Inventory"] = [hidden]
    assert call("list_inventory")["data"][0]["site_cost"] is None
    answer = call("get_stock_report", report="totals")
    assert "1 products in stock have no cost" in answer["warnings"][0]


def test_inventory_by_warehouse_names_the_warehouse(api, call):
    api.collections["/Warehouses"] = [{"ID": 7, "Name": "Main", "WarehouseType": 1}]
    api.objects["/Inventory/Warehouses?productID=A"] = [{"WarehouseID": 7, "AvailableQty": 3, "PhysicalQty": 4}]
    assert call("get_inventory_by_warehouse", skus=["A"])["data"] == [
        {"sku": "A", "warehouse_id": 7, "available_qty": 3, "physical_qty": 4, "warehouse": "Main"}
    ]
    assert call("list_warehouses")["data"][0]["warehouse_type"] == "FBA"


def test_products_and_channel_prices(api, call):
    api.collections["/Catalog"] = [{"ID": "A", "EnabledOnChannels": [4, 42], "QtySold30": 0}]
    api.objects["/Catalog/Prices?productID=A"] = {
        "SitePrice": 9.99,
        "StopLossPrice": 5,
        "ChannelsPrices": [{"ChannelID": 4, "Price": 10.99}],
    }
    assert call("list_products", active=True)["data"][0]["enabled_channels"] == ["Amazon", "Walmart"]
    assert api.requests[0].url.params["model.activeStatus"] == "1"
    price = call("get_product_prices", skus=["A"])["data"][0]
    assert (price["channel"], price["price"], price["site_price"]) == ("Amazon", 10.99, 9.99)


def test_overdue_purchase_orders(api, call):
    late = {"PurchaseOrderStatus": 1, "ReceivingStatus": 1, "ExpectedDeliveryDate": "2020-01-01T00:00:00"}
    api.collections["/PurchaseOrders"] = [
        {"ID": 1, **late},
        {"ID": 2, **late, "ReceivingStatus": 2},
        {"ID": 3, **late, "PurchaseOrderStatus": 4},
        {"ID": 4, **late, "ExpectedDeliveryDate": "0001-01-01T00:00:00"},
    ]
    rows = call("list_purchase_orders", po_statuses=["Ordered"])["data"]
    assert [row["is_overdue"] for row in rows] == [True, False, False, False]
    assert rows[0]["po_status"] == "Ordered"


def test_one_purchase_order(api, call):
    api.objects["/PurchaseOrders/9"] = {
        "Purchase": {"POId": 9, "VendorId": 3},
        "Statuses": {"Status": 5},
        "TotalInfo": {"GrandTotal": 70},
        "Items": [{"ProductID": "A", "QtyOrdered": 10, "QtyReceived": 4}],
    }
    answer = call("get_purchase_order", po_id=9)
    assert (answer["po_id"], answer["po_status"], answer["totals"]["grand_total"]) == (9, "Completed", 70)
    assert answer["items"][0]["qty_received"] == 4
    with pytest.raises(ToolError, match="Check the id"):
        call("get_purchase_order", po_id=10)


def test_returns_by_reason(api, call):
    def rma(rma_id, *items):
        created = "2026-11-05T00:00:00"
        return {"ID": rma_id, "CreatedOn": created, "TotalRefunded": 20, "OrderSource": 4, "Items": list(items)}

    api.collections["/Rma"] = [
        rma(1, {"SKU": "A", "ReasonName": "Damaged", "QtyReturned": 1}),
        rma(2, {"SKU": "A", "ReasonName": "Damaged", "QtyReturned": 2}, {"SKU": "B", "ReasonName": "Late"}),
    ]
    period = {"created_from": "2026-11-01", "created_to": "2026-11-30"}
    by_reason = call("get_returns_summary", **period, group_by=["return_reason"])
    assert [(row["return_reason"], row["returns"], row["qty_returned"]) for row in by_reason["data"]] == [
        ("Damaged", 2, 3),
        ("Late", 1, 0),
    ]
    assert "total_refunded" not in by_reason["data"][0]
    assert call("get_returns_summary", **period, group_by=["channel"])["data"][0]["total_refunded"] == 40


def test_saved_views(api, call):
    api.objects["/Orders/Views"] = [{"ID": 5, "Name": "Late orders"}]
    api.collections["/Orders/GetAllByView"] = [order(1)]
    view = call("list_saved_views", kind="orders")["data"][0]
    assert view == {"view_id": 5, "view_name": "Late orders"}
    assert call("get_saved_view", kind="orders", view_id=5)["data"][0]["order_id"] == 1


@pytest.mark.parametrize(
    ("tool", "path", "arguments"),
    [
        ("list_vendors", "/Vendors", {"names": ["X"]}),
        ("list_vendor_products", "/Vendors/3/products", {"vendor_id": 3, "sku": "A"}),
        ("list_shipping_containers", "/ShippingContainers", {"po_ids": [1], "skus": ["A"]}),
        ("list_warehouse_transfers", "/WarehouseInventoryTransfers", {"statuses": ["Shipped"], "from_warehouse_id": 1}),
        ("list_returns", "/Rma", {"rma_statuses": ["Open"], "order_ids": [1]}),
        ("list_companies", "/Companies", {}),
    ],
)
def test_the_other_lists(api, call, tool, path, arguments):
    api.collections[path] = [{"ID": 1}]
    assert call(tool, **arguments)["returned"] == 1


def test_an_empty_period(api, call):
    api.collections["/Orders"] = []
    answer = call("get_sales_summary", **NOVEMBER, group_by=["month"])
    assert (answer["data"], answer["totals"], answer["warnings"]) == ([], [], [])
