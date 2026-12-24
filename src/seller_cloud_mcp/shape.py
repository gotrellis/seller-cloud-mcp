"""Turn Sellercloud's records into flat, named rows.

Each mapping below is ``output column -> source field``, with a decoder where the source is a code.
Customer names, emails, phone numbers, street addresses and free-text notes are left out on purpose: reports don't
need them, and what is never returned can't leak into a chat or a saved report.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from seller_cloud_mcp import codes

Decoder = Callable[[Any], Any]
Fields = Mapping[str, str | tuple[str, Decoder]]


def _date(value: Any) -> Any:
    """Drop .NET's "no date" (year 1), which otherwise reads as a real, very late date."""
    return None if not value or str(value).startswith("0001-") else value


def _of(table: Mapping[int, str]) -> Decoder:
    return partial(codes.label, table)


def _channels(value: Any) -> Any:
    return [codes.label(codes.CHANNELS, code) for code in value] if isinstance(value, list) else value


ORDER: Fields = {
    "order_id": "ID",
    "channel_order_id": "OrderSourceOrderID",
    "channel": ("OrderSource", _of(codes.CHANNELS)),
    "company_id": "CompanyID",
    "company": "CompanyName",
    "customer_id": "UserID",
    "order_date": ("TimeOfOrder", _date),
    "ship_date": ("ShipDate", _date),
    "order_status": ("StatusCode", _of(codes.ORDER_STATUSES)),
    "shipping_status": ("ShippingStatus", _of(codes.ORDER_SHIPPING_STATUSES)),
    "payment_status": ("PaymentStatus", _of(codes.PAYMENT_STATUSES)),
    "currency": ("OrderCurrencyCode", _of(codes.CURRENCIES)),
    "grand_total": "GrandTotal",
    "shipping_total": "ShippingTotal",
    "tax_total": "TaxTotal",
    "discount_total": "OrderDiscountsTotal",
    "shipping_carrier": "ShippingCarrier",
    "shipping_service": "ShippingService",
    "tracking_number": "TrackingNumber",
    "ship_to_state": "ShippingState",
    "ship_to_country": "ShippingCountry",
    "promise_date": ("OrderShippingPromiseDate", _date),
    "delivery_date": ("DeliveryDate", _date),
}

ORDER_ITEM: Fields = {
    "sku": "ProductID",
    "product_name": "DisplayName",
    "qty": "Qty",
    "qty_shipped": "QtyShipped",
    "qty_returned": "QtyReturned",
    "unit_price": "AdjustedSitePrice",
    "line_total": "LineTotal",
}

ORDER_LIST_ITEM: Fields = {**ORDER_ITEM, "ship_from_warehouse": "ShipFromWarehouseName"}

PACKAGE: Fields = {
    "tracking_number": "TrackingNumber",
    "weight": "Weight",
    "shipping_cost": "ShippingCost",
    "estimated_delivery_date": ("EstimatedDeliveryDate", _date),
    "delivery_date": ("DeliveryDate", _date),
}

ORDER_DETAILS: Fields = {
    "channel": ("OrderSource", _of(codes.CHANNELS)),
    "channel_order_id": "OrderSourceOrderId",
    "company_id": "CompanyId",
    "customer_id": "CustomerID",
    "order_date": ("OrderDate", _date),
    "currency": ("CurrencyCode", _of(codes.CURRENCIES)),
}

ORDER_DETAIL_STATUSES: Fields = {
    "order_status": ("OrderStatus", _of(codes.ORDER_STATUSES)),
    "shipping_status": ("ShippingStatus", _of(codes.ORDER_SHIPPING_STATUSES)),
    "payment_status": ("PaymentStatus", _of(codes.PAYMENT_STATUSES)),
}

ORDER_TOTALS: Fields = {
    "subtotal": "SubTotal",
    "discount": "Discount",
    "shipping": "Shipping",
    "shipping_discount": "ShippingDiscount",
    "handling": "Handling",
    "tax": "Tax",
    "duties": "Duties",
    "insurance": "Insurance",
    "gift_wrap": "GiftWrap",
    "grand_total": "GrandTotal",
}

ORDER_SHIPPING: Fields = {
    "carrier": "Carrier",
    "service": "ServiceName",
    "ship_date": ("ShipDate", _date),
    "promise_date": ("OrderShippingPromiseDate", _date),
    "estimated_delivery_date": ("EstimatedDeliveryDate", _date),
    "cost_of_shipping": "CostOfShipping",
}

ORDER_PAYMENTS: Fields = {
    "total": "Total",
    "received": "Received",
    "refunded": "Refunded",
    "remaining_due": "RemainingDues",
}

_STOCK: Fields = {
    "sku": "ID",
    "product_name": "ProductName",
    "company_id": "CompanyID",
    "company": "CompanyName",
    "brand": "BrandName",
    "product_type": "ProductType",
    "default_vendor": "DefaultVendor",
    "active_status": "ActiveStatus",
    "is_kit": "IsKit",
    "shadow_of": "ShadowOf",
    "upc": "UPC",
    "asin": "ASIN",
    "available_qty": "InventoryAvailableQty",
    "physical_qty": "PhysicalQty",
    "reserved_qty": "ReservedQty",
    "on_order_qty": "OnOrder",
    "back_order_qty": "OnBackOrder",
    "fba_qty": "AggregatePhysicalQtyFBA",
    "qty_sold_15d": "QtySold15",
    "qty_sold_30d": "QtySold30",
    "qty_sold_60d": "QtySold60",
    "qty_sold_90d": "QtySold90",
    "qty_sold_180d": "QtySold180",
    "qty_sold_365d": "QtySold365",
    "qty_sold_ytd": "QtySoldYTD",
    "site_cost": "SiteCost",
    "average_cost": "AverageCost",
    "last_cost": "LastCost",
    "site_price": "SitePrice",
    "list_price": "ListPrice",
    "wholesale_price": "WholeSalePrice",
}

INVENTORY: Fields = {
    **_STOCK,
    "expected_delivery_date": ("ExpectedDeliveryDate", _date),
    "stock_updated_at": ("LastAggregateDate", _date),
}

PRODUCT: Fields = {
    **_STOCK,
    "map_price": "MAPPrice",
    "manufacturer_sku": "ManufacturerSKU",
    "enabled_channels": ("EnabledOnChannels", _channels),
    "created_date": ("DateCreated", _date),
}

CHANNEL_PRICE: Fields = {
    "channel": ("ChannelID", _of(codes.CHANNELS)),
    "price": "Price",
    "uses_site_price": "UseDefaultSitePrice",
}

WAREHOUSE_STOCK: Fields = {
    "sku": "ProductID",
    "warehouse_id": "WarehouseID",
    "available_qty": "AvailableQty",
    "physical_qty": "PhysicalQty",
}

PURCHASE_ORDER: Fields = {
    "po_id": "ID",
    "title": "PurchaseTitle",
    "company_id": "CompanyID",
    "vendor_id": "VendorID",
    "warehouse_id": "WarehouseID",
    "po_status": ("PurchaseOrderStatus", _of(codes.PO_STATUSES)),
    "receiving_status": ("ReceivingStatus", _of(codes.PO_RECEIVING_STATUSES)),
    "shipping_status": ("PurchaseOrdersShippingStatus", _of(codes.PO_SHIPPING_STATUSES)),
    "payment_status": ("PaymentStatus", _of(codes.PAYMENT_STATUSES)),
    "is_approved": "PurchaseOrdersApproved",
    "created_date": ("CreatedOn", _date),
    "ordered_date": ("DateOrdered", _date),
    "shipped_date": ("ShippedOn", _date),
    "expected_delivery_date": ("ExpectedDeliveryDate", _date),
    "unit_count": "UnitCounts",
    "shipping_total": "ShippingTotal",
    "tax_total": "TaxTotal",
    "grand_total": "GrandTotal",
    "balance_due": "TotalBalance",
    "vendor_invoice_number": "VendorInvoiceNumber",
    "tracking_number": "TrackingNumber",
}

PO_DETAILS: Fields = {
    "po_id": "POId",
    "title": "Description",
    "company_id": "CompanyId",
    "vendor_id": "VendorId",
    "warehouse_id": "DefaultWarehouseID",
    "currency": ("CurrencyCode", _of(codes.CURRENCIES)),
    "ordered_date": ("OrderedOn", _date),
    "expected_delivery_date": ("ExpectedDelivery", _date),
    "cancel_by_date": ("CancelByDate", _date),
}

PO_DETAIL_STATUSES: Fields = {
    "po_status": ("Status", _of(codes.PO_STATUSES)),
    "receiving_status": ("ReceivingStatus", _of(codes.PO_RECEIVING_STATUSES)),
    "shipping_status": ("ShippingStatus", _of(codes.PO_SHIPPING_STATUSES)),
    "payment_status": ("PaymentStatus", _of(codes.PAYMENT_STATUSES)),
    "is_approved": "IsApproved",
}

PO_TOTALS: Fields = {
    "subtotal": "SubTotal",
    "discount_total": "DiscountTotal",
    "shipping_total": "ShippingTotal",
    "customs_total": "CustomsTotal",
    "tax_total": "TaxTotal",
    "grand_total": "GrandTotal",
    "total_paid": "TotalPaid",
    "total_received_value": "TotalReceived",
    "total_unreceived_value": "UnreceivedTotal",
}

PO_ITEM: Fields = {
    "sku": "ProductID",
    "vendor_sku": "VendorSKU",
    "product_name": "ProductName",
    "qty_ordered": "QtyOrdered",
    "qty_received": "QtyReceived",
    "qty_on_hand": "QtyOnHand",
    "unit_price": "UnitPrice",
    "line_total": "Total",
    "expected_delivery_date": ("ExpectedDeliveryDate", _date),
}

VENDOR: Fields = {"vendor_id": "ID", "vendor": "Name", "is_default": "IsDefault"}

VENDOR_PRODUCT: Fields = {
    "vendor_id": "VendorID",
    "sku": "ProductSKU",
    "vendor_sku": "VendorSKU",
    "product_name": "ProductName",
    "price": "Price",
    "qty_per_case": "QtyPerCase",
    "price_per_case": "PricePerCase",
    "vendor_qty": "Qty",
    "is_available": "IsAvailable",
    "modified_date": ("DateModified", _date),
}

CONTAINER: Fields = {
    "container_id": "ID",
    "container_name": "ContainerName",
    "vendor_id": "VendorID",
    "vendor": "VendorName",
    "company_id": "CompanyID",
    "container_status": ("ContainerStatus", _of(codes.CONTAINER_STATUSES)),
    "shipping_status": ("ShippingStatus", _of(codes.CONTAINER_SHIPPING_STATUSES)),
    "receiving_warehouse_id": "ReceivingWarehouseID",
    "receiving_warehouse": "ReceivingWarehouse",
    "port": "PortName",
    "vessel_number": "VesselNumber",
    "shipped_date": ("ShippedOn", _date),
    "estimated_arrival_date": ("EstimatedArrivalDate", _date),
    "received_date": ("ReceivedDate", _date),
    "total_qty": "TotalQty",
    "total_received_qty": "TotalReceived",
    "total_cost": "TotalCost",
    "shipping_cost": "ShippingCost",
}

RETURN: Fields = {
    "rma_id": "ID",
    "order_id": "CreatedForOrderID",
    "channel": ("OrderSource", _of(codes.CHANNELS)),
    "company_id": "CompanyID",
    "company": "Company",
    "customer_id": "CustomerID",
    "rma_status": ("RMAStatusCode", _of(codes.RMA_STATUSES)),
    "created_date": ("CreatedOn", _date),
    "received_date": ("ReceivedOn", _date),
    "closed_date": ("ClosedOn", _date),
    "total_refunded": "TotalRefunded",
    "return_label_charges": "ReturnLabelCharges",
    "replacement_order_id": "ReplacementOrderId",
    "tracking_number": "TrackingNumber",
}

RETURN_ITEM: Fields = {
    "sku": "SKU",
    "return_reason": "ReasonName",
    "resolution": ("Resolution", _of(codes.RETURN_RESOLUTIONS)),
    "qty_returned": "QtyReturned",
    "qty_received": "QtyReceived",
    "returned_to_warehouse_id": "ReturnedToWarehouseID",
}

WAREHOUSE: Fields = {
    "warehouse_id": "ID",
    "warehouse": "Name",
    "warehouse_type": ("WarehouseType", _of(codes.WAREHOUSE_TYPES)),
    "is_default": "IsDefault",
    "is_sellable": "IsSellAble",
}

TRANSFER: Fields = {
    "transfer_id": "ID",
    "title": "Title",
    "transfer_status": ("Status", _of(codes.TRANSFER_STATUSES)),
    "company_id": "CompanyID",
    "from_warehouse_id": "FromWarehouseID",
    "to_warehouse_id": "ToWarehouseID",
    "created_date": ("CreatedOn", _date),
    "requested_date": ("RequestedOn", _date),
    "shipped_date": ("ShippedOn", _date),
    "received_date": ("ReceivedOn", _date),
}

COMPANY: Fields = {
    "company_id": "ID",
    "company": "CompanyName",
    "is_default": "IsDefaultCompany",
    "is_disabled": "IsDisabled",
    "enabled_channels": ("EnabledOnChannels", _channels),
}

SAVED_VIEW: Fields = {"view_id": "ID", "view_name": "Name"}


def row(record: Mapping[str, Any] | None, fields: Fields) -> dict[str, Any]:
    record = record or {}
    out = {}
    for name, source in fields.items():
        if isinstance(source, tuple):
            key, decode = source
            out[name] = decode(record.get(key))
        else:
            out[name] = record.get(source)
    return out


def stock_row(record: Mapping[str, Any], fields: Fields) -> dict[str, Any]:
    """An inventory or catalog row, with costs the employee may not see as null rather than 0."""
    out = row(record, fields)
    for column, flag in (
        ("site_cost", "SiteCostVisible"),
        ("last_cost", "LastCostVisible"),
        ("wholesale_price", "WholeSalePriceVisible"),
    ):
        if record.get(flag) is False:
            out[column] = None
    out["days_of_cover"] = days_of_cover(out)
    return out


def days_of_cover(stock: Mapping[str, Any]) -> float | None:
    """How long the available stock lasts at the last 30 days' pace. None when nothing sold."""
    sold = stock.get("qty_sold_30d") or 0
    if sold <= 0:
        return None
    return round(max(stock.get("available_qty") or 0, 0) / (sold / 30), 1)
