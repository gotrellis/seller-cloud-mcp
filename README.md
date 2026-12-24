# seller-cloud-mcp

[![CI](https://github.com/gotrellis/seller-cloud-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/gotrellis/seller-cloud-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A read-only [Model Context Protocol](https://modelcontextprotocol.io) server for
[Sellercloud](https://sellercloud.com). It lets Claude and other MCP clients answer questions about your orders,
profit, inventory, purchasing and returns, without being able to change anything.

> **Status: alpha, not yet tested against a live Sellercloud account.** It is built from Sellercloud's published REST
> API description and tested against a fake server that follows it. Compare its figures with Sellercloud's own reports
> before you rely on them, and please [report what you find](https://github.com/gotrellis/seller-cloud-mcp/issues).

This is an independent project. It is not made, endorsed or supported by Sellercloud.

Ask things like:

- *What were last month's sales by channel, compared with the month before?*
- *Which SKUs lost money in November?*
- *What will run out in the next two weeks, and is any of it on order?*
- *Which purchase orders are overdue?*
- *What are the most common return reasons for this SKU?*

## Contents

[Quick start](#quick-start) · [Configuration](#configuration) · [Tools](#tools) ·
[How the numbers work](#how-the-numbers-work) · [Security and privacy](#security-and-privacy) ·
[Limitations](#limitations) · [Troubleshooting](#troubleshooting) · [Development](#development)

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python 3.11 or later if you don't
have it, and a Sellercloud employee login that may use the API. Create a separate employee with view-only permissions
for this.

**Claude Desktop, and other clients with a JSON config.** Add this to the client's MCP configuration (in Claude Desktop:
Settings → Developer → Edit Config), then restart it:

```json
{
  "mcpServers": {
    "sellercloud": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/gotrellis/seller-cloud-mcp", "seller-cloud-mcp"],
      "env": {
        "SELLERCLOUD_TEAM": "your-team",
        "SELLERCLOUD_USERNAME": "reporting@example.com",
        "SELLERCLOUD_PASSWORD": "your-password"
      }
    }
  }
}
```

**Claude Code:**

```bash
claude mcp add sellercloud \
  -e SELLERCLOUD_TEAM=your-team \
  -e SELLERCLOUD_USERNAME=reporting@example.com \
  -e SELLERCLOUD_PASSWORD=your-password \
  -- uvx --from git+https://github.com/gotrellis/seller-cloud-mcp seller-cloud-mcp
```

Then ask *"List my Sellercloud companies"* to check the connection.

To stay on one version, add a commit to the address: `git+https://github.com/gotrellis/seller-cloud-mcp@<commit>`.

## Configuration

The server is configured with environment variables. It does not read a `.env` file by itself; `.env.example` is there
for tools that do.

| Variable | Required | Description |
|---|---|---|
| `SELLERCLOUD_USERNAME` | Yes | The employee's username. |
| `SELLERCLOUD_PASSWORD` | Yes | The employee's password. |
| `SELLERCLOUD_TEAM` | One of these two | The team name you sign in to Sellercloud with. Your API server is looked up from it. |
| `SELLERCLOUD_API_URL` | One of these two | Your API server, e.g. `https://xx.api.sellercloud.com/rest`. Used instead of the team name when both are set. |

It speaks MCP over stdio, and one process serves one Sellercloud account.

## Tools

There are 22 tools, all marked read-only. Their full names start with `sellercloud_`.

### Orders and profit

| Tool | What it answers |
|---|---|
| `list_orders` | Orders by date, status, channel, company, warehouse, SKU or order number |
| `get_order` | One order in full: items, totals, payments, shipping and packages |
| `get_sales_summary` | Sales totals by day, week, month, channel, company, status, state, country or SKU |
| `get_order_profit` | Costs, fees and profit for specific orders |
| `get_profit_summary` | Profit totals and margin, by the same groups as sales |

### Products and inventory

| Tool | What it answers |
|---|---|
| `list_products` | Catalog products with prices, costs and enabled channels |
| `get_product_prices` | Each SKU's price on every channel |
| `list_inventory` | Stock per SKU: available, reserved, on order, FBA, units sold and days of cover |
| `get_inventory_by_warehouse` | Stock per SKU and warehouse |
| `get_stock_report` | What is running low, what isn't moving, and what the stock is worth |

### Purchasing

| Tool | What it answers |
|---|---|
| `list_purchase_orders` | Purchase orders by date and status, with overdue ones marked |
| `get_purchase_order` | One purchase order with quantities ordered and received |
| `list_vendors` | Vendors and their ids |
| `list_vendor_products` | What a vendor supplies, with its SKUs and prices |
| `list_shipping_containers` | Inbound containers, their status and arrival dates |

### Returns

| Tool | What it answers |
|---|---|
| `list_returns` | Returns (RMAs) with items, reasons and refunds |
| `get_returns_summary` | Return totals by period, channel, company, status, SKU or reason |

### Reference

| Tool | What it answers |
|---|---|
| `list_companies` | Companies in the account and their channels |
| `list_warehouses` | Warehouses and their types |
| `list_warehouse_transfers` | Stock transfers between warehouses |
| `list_saved_views` | The order, product and inventory views saved by this employee |
| `get_saved_view` | The records in one of those views |

### What a tool returns

List and summary tools return flat rows under `data`. The rest says how complete they are. For example,
`get_sales_summary` with `group_by: ["channel"]`:

```json
{
  "data": [
    {
      "channel": "Amazon",
      "currency": "USD",
      "orders": 2,
      "units": 4,
      "grand_total": 150,
      "shipping_total": 20,
      "tax_total": 10,
      "discount_total": 0,
      "average_order_value": 75.0
    }
  ],
  "groups": 1,
  "totals": [
    {
      "currency": "USD",
      "orders": 2,
      "units": 4,
      "grand_total": 150,
      "shipping_total": 20,
      "tax_total": 10,
      "discount_total": 0,
      "average_order_value": 75.0
    }
  ],
  "orders_counted": 2,
  "orders_excluded": 1,
  "warnings": []
}
```

## How the numbers work

- **A summary covers everything or refuses.** It reads every matching record. Above `max_records` it returns an error
  asking for a narrower period or a higher limit, never a partial total.
- **Sales** are order grand totals, which include shipping and tax and are before refunds. By SKU they are line totals.
  Canceled, void, quote and shopping-cart orders are left out unless you ask for them by status.
- **Profit** is Sellercloud's own profit and loss, not a recalculation. Orders without a profit figure are counted as
  missing, not as zero. Until a channel settles an order, its fees are estimates; the answer says how many are settled.
- **Currencies are never added together** in sales and profit. Sellercloud gives refunds on returns without a currency,
  so take care with refund totals if you sell in several.
- **Days of cover** is available stock divided by average daily sales over the last 30 days.
- **Stock value** is physical quantity at average cost, or site cost when there is no average. Kits and shadow SKUs are
  left out, because their stock belongs to other products.
- **Dates** are inclusive and in your Sellercloud server's time zone. Weeks start on Monday.

## Security and privacy

- **It can only read.** The client sends GET requests, plus two POSTs that change nothing: sign-in and
  `Orders/ProfitAndLoss`. Still use an employee with view-only permissions, so that the login itself can't do more.
- **Your password goes only to Sellercloud.** API addresses must be HTTPS on `sellercloud.com` or `sellercloud.us`. The
  password is not written to disk or included in error messages. MCP clients usually keep their configuration in plain
  text, so protect that file.
- **Customer contact details are left out**: no names, emails, phone numbers, street addresses or notes. Customer ids,
  order numbers, tracking numbers, states and countries are returned.
- **Everything else goes to your MCP client**, and from there to the model it uses. That includes your costs and margins.

To report a security problem, please don't include the details in a public issue. Open one that asks for a private
contact.

## Limitations

- **Volume.** Sellercloud returns 50 rows per call and allows 10,800 calls an hour. 5,000 orders take 100 calls, and
  their profit another 100. At most four calls run at once. Large periods are slow, and some clients time out.
- **Vendor filter.** Sellercloud can't filter purchase orders by vendor.
- **No writes.** Changing data in Sellercloud is out of scope for this server.

Not yet confirmed on a live account:

- whether an employee with two-factor authentication can sign in to the API;
- the date filter format (`MM/DD/YYYY HH:MM:SS`). The sales, profit and returns summaries warn when dates come back
  outside the period, which would mean the filter was ignored;
- how many orders Sellercloud accepts in one profit request. The server asks for 50 at a time.

## Troubleshooting

| Message | What to do |
|---|---|
| `Sellercloud is not configured` | Set the variables it names, in the client's configuration rather than your shell. |
| `Could not find the Sellercloud server for team` | Check the team name, or set `SELLERCLOUD_API_URL`. |
| `Sellercloud refused the sign-in` | Check the username and password. Two-factor authentication may also block it. After fixing it, restart the server: a refused password isn't tried again, so the account doesn't get locked. |
| `The Sellercloud employee is not allowed to read` | Ask a Sellercloud admin for view permission on that data. |
| `... match, more than the ... this call may read` | Ask for a shorter period, or a higher `max_records`. |
| `hourly API limit ... has been reached` | Wait for the reset time in the message. Other integrations may share the limit. |

## Development

```bash
git clone https://github.com/gotrellis/seller-cloud-mcp
cd seller-cloud-mcp
uv sync
```

Run the tests and linters, which need no Sellercloud account:

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

| File | Purpose |
|---|---|
| `server.py` | The tools and their parameters |
| `client.py` | Sign-in, paging, retries and rate limits |
| `reports.py` | Totals and stock calculations |
| `shape.py` | Which Sellercloud fields become which columns |
| `codes.py` | Names for Sellercloud's numeric codes |
| `config.py` | Environment variables |

`tests/api_contract.json` lists the parameters and fields of the endpoints used, taken from Sellercloud's Swagger
document (`https://<your-server>.api.sellercloud.com/rest/swagger/docs/v1`). Tests fail when the code uses a name that
isn't in it. When you add an endpoint, add it there from the Swagger document, not from memory.

## Contributing

Issues and pull requests are welcome. Reports from real accounts are especially useful: say which tool you called, what
Sellercloud's own report showed, and what came back. Remove customer and business data first.

In a pull request, include tests, keep every tool read-only, and don't return customer contact details.

## License

[MIT](LICENSE) © 2026 Trellis. Sellercloud is a trademark of its owner.
