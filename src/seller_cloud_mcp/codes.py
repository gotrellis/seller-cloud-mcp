"""Sellercloud's numeric codes and their names.

Channel and currency codes come from the REST API's Swagger document, the statuses from the
"Resources" pages on developer.sellercloud.com. A code that is not listed here is passed through as
``"Unknown (<code>)"`` rather than dropped, so a new channel shows up in a report instead of vanishing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

CHANNELS: dict[int, str] = {
    0: "Local_Store",
    1: "eBayOrder",
    2: "eBaySingleItem",
    3: "Yahoo",
    4: "Amazon",
    5: "PriceGrabber",
    6: "Website",
    7: "Buy",
    12: "NewEggMall",
    15: "Magento",
    16: "QuickBooks",
    17: "RMS",
    18: "Cart32",
    19: "Sears",
    20: "FBA",
    21: "Wholesale",
    22: "Overstock",
    23: "NewEggdotcom",
    24: "Etsy",
    25: "Bonanza",
    26: "PriceFalls",
    27: "Wayfair",
    28: "UnbeatableSale",
    29: "VendorCentral",
    30: "Hayneedle",
    31: "SmartBargains",
    32: "uBid",
    33: "ATGStores",
    34: "StacksAndStacks",
    35: "Sharkstores",
    36: "BestBuy",
    37: "Kohls",
    38: "Staples",
    39: "OneStopPlus",
    40: "Meijer",
    41: "Sonsi",
    42: "Walmart",
    43: "HSN",
    44: "NewEgg_Business",
    45: "KMart",
    46: "Wish",
    47: "SPRichards",
    48: "FingerHut",
    49: "Groupon",
    50: "Walmart_Marketplace",
    51: "ShopHQ",
    52: "PriceMinister",
    53: "GS",
    54: "DrugStore",
    55: "MercadoLibre",
    56: "JET",
    57: "ElevenMain",
    58: "SearsVendor",
    59: "Choxi",
    60: "TradeMe",
    61: "Tanga",
    62: "Target",
    63: "GrouponMarketplace",
    64: "Reverb",
    65: "BedBathAndBeyond",
    66: "Dropship_Central",
    67: "DSW",
    68: "Houzz",
    69: "Gilt",
    70: "BestBuyDS",
    71: "TopHatter",
    72: "HomeDepot",
    73: "MassGenie",
    74: "Cdiscount",
    75: "GrouponGateway",
    76: "SBN",
    77: "GoogleExpress",
    78: "Target_Plus",
    79: "WFS",
    80: "BackMarket",
    81: "AWD",
    82: "Integration_Manager",
}

CURRENCIES: dict[int, str] = {
    0: "USD",
    1: "GBP",
    2: "JPY",
    3: "EUR",
    4: "CAD",
    5: "AUD",
    6: "MXN",
    7: "TWD",
    8: "CNY",
    9: "AFA",
    10: "ALL",
    11: "DZD",
    12: "ADP",
    13: "AOA",
    14: "ARS",
    15: "AMD",
    16: "AWG",
    17: "AZM",
    18: "BSD",
    19: "BHD",
    20: "BDT",
    21: "BBD",
    22: "BYR",
    23: "BZD",
    24: "BMD",
    25: "BTN",
    26: "INR",
    27: "BOV",
    28: "BOB",
    29: "BAM",
    30: "BWP",
    31: "BRL",
    32: "BND",
    33: "BGL",
    34: "BGN",
    35: "BIF",
    36: "KHR",
    37: "CVE",
    38: "KYD",
    39: "XAF",
    40: "CLF",
    41: "CLP",
    42: "COP",
    43: "KMF",
    44: "CDF",
    45: "CRC",
    46: "HRK",
    47: "CUP",
    48: "CYP",
    49: "CZK",
    50: "DKK",
    51: "DJF",
    52: "DOP",
    53: "TPE",
    54: "ECV",
    55: "ECS",
    56: "EGP",
    57: "SVC",
    58: "ERN",
    59: "EEK",
    60: "ETB",
    61: "FKP",
    62: "FJD",
    63: "GMD",
    64: "GEL",
    65: "GHC",
    66: "GIP",
    67: "GTQ",
    68: "GNF",
    69: "GWP",
    70: "GYD",
    71: "HTG",
    72: "HNL",
    73: "HKD",
    74: "HUF",
    75: "ISK",
    76: "IDR",
    77: "IRR",
    78: "IQD",
    79: "ILS",
    80: "JMD",
    81: "JOD",
    82: "KZT",
    83: "KES",
    84: "KPW",
    85: "KRW",
    86: "KWD",
    87: "KGS",
    88: "LAK",
    89: "LVL",
    90: "LBP",
    91: "LSL",
    92: "LRD",
    93: "LYD",
    94: "CHF",
    95: "LTL",
    96: "MOP",
    97: "MKD",
    98: "MGF",
    99: "MWK",
    100: "MYR",
    101: "MVR",
    102: "MTL",
    103: "MRO",
    104: "MUR",
    105: "MXV",
    106: "MDL",
    107: "MNT",
    108: "XCD",
    109: "MZM",
    110: "MMK",
    111: "ZAR",
    112: "NAD",
    113: "NPR",
    114: "ANG",
    115: "XPF",
    116: "NZD",
    117: "NIO",
    118: "NGN",
    119: "NOK",
    120: "OMR",
    121: "PKR",
    122: "PAB",
    123: "PGK",
    124: "PYG",
    125: "PEN",
    126: "PHP",
    127: "PLN",
    128: "QAR",
    129: "ROL",
    130: "RUB",
    131: "RUR",
    132: "RWF",
    133: "SHP",
    134: "WST",
    135: "STD",
    136: "SAR",
    137: "SCR",
    138: "SLL",
    139: "SGD",
    140: "SKK",
    141: "SIT",
    142: "SBD",
    143: "SOS",
    144: "LKR",
    145: "SDD",
    146: "SRG",
    147: "SZL",
    148: "SEK",
    149: "SYP",
    150: "TJS",
    151: "TZS",
    152: "THB",
    153: "XOF",
    154: "TOP",
    155: "TTD",
    156: "TND",
    157: "TRY",
    158: "TMM",
    159: "UGX",
    160: "UAH",
    161: "AED",
    162: "USS",
    163: "USN",
    164: "UYU",
    165: "UZS",
    166: "VUV",
    167: "VEB",
    168: "VND",
    169: "MAD",
    170: "YER",
    171: "YUM",
    172: "ZMK",
    173: "ZWD",
    174: "ATS",
}

ORDER_STATUSES: dict[int, str] = {
    -1: "Canceled",
    1: "ShoppingCart",
    2: "InProcess",
    3: "Completed",
    100: "ProblemOrder",
    200: "OnHold",
    300: "Quote",
    999: "Void",
}

#: Orders that never became a sale. Sales and profit summaries leave them out unless asked.
NON_SALE_ORDER_STATUSES = frozenset({-1, 1, 300, 999})

ORDER_SHIPPING_STATUSES: dict[int, str] = {
    0: "Unknown",
    1: "Unshipped",
    2: "PartiallyShipped",
    3: "FullyShipped",
    4: "ReadyForPickup",
}

PAYMENT_STATUSES: dict[int, str] = {
    10: "NoPayment",
    20: "Authorized",
    30: "Charged",
    40: "Uncleared",
    50: "PartialRefund",
    60: "FullRefund",
    70: "PartiallyPaid",
    80: "EbayPaid",
    99: "PaymentError",
}

PO_STATUSES: dict[int, str] = {
    0: "Saved",
    1: "Ordered",
    2: "Pending",
    3: "Received",
    4: "Cancelled",
    5: "Completed",
}

PO_RECEIVING_STATUSES: dict[int, str] = {0: "None", 1: "PartiallyReceived", 2: "FullyReceived"}

PO_SHIPPING_STATUSES: dict[int, str] = {0: "None", 1: "PartiallyShipped", 2: "FullyShipped"}

RMA_STATUSES: dict[int, str] = {0: "Open", 1: "OnHold", 2: "Processing", 3: "Closed"}

RETURN_RESOLUTIONS: dict[int, str] = {
    0: "NotDecided",
    1: "Refund",
    2: "Replace",
    3: "Reject",
    4: "Exchange",
    5: "Repair",
}

TRANSFER_STATUSES: dict[int, str] = {
    0: "Pending",
    1: "Requested",
    2: "Shipped",
    3: "Received",
    10: "PartiallyPicked",
    15: "FullyPicked",
    20: "PartiallyReceived",
    88: "Rejected",
    99: "Cancelled",
}

CONTAINER_STATUSES: dict[int, str] = {0: "Saved", 1: "Ordered", 2: "Pending", 3: "Received", 4: "Completed"}

CONTAINER_SHIPPING_STATUSES: dict[int, str] = {
    0: "Arrived",
    1: "NotArrived",
    2: "Shipped",
    3: "NotShipped",
    4: "ReceivingErrors",
}

WAREHOUSE_TYPES: dict[int, str] = {
    0: "Normal",
    1: "FBA",
    2: "Untested",
    3: "Interim",
    4: "DropShip",
    5: "NewEgg",
    6: "Cdiscount",
    7: "WFS",
    8: "AWD",
}


def label(table: Mapping[int, str], code: object) -> str | None:
    if code is None:
        return None
    return table.get(code, f"Unknown ({code})") if isinstance(code, int) else str(code)


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def resolve(table: Mapping[int, str], names: Iterable[str] | None, what: str) -> list[int] | None:
    """Turn the names a caller filtered by into codes, ignoring case, spaces and punctuation.

    An unknown name is an error that lists the valid ones. Dropping it would widen the filter and
    answer a different question than the one asked.
    """
    if not names:
        return None
    by_name = {_key(name): code for code, name in table.items()}
    codes = []
    for name in names:
        code = by_name.get(_key(str(name)))
        if code is None and str(name).lstrip("-").isdigit() and int(name) in table:
            code = int(name)
        if code is None:
            raise ValueError(f"Unknown {what} {name!r}. Use one of: {', '.join(table.values())}.")
        codes.append(code)
    return codes
