# seller-cloud-mcp

A read-only MCP server for reporting on a [Sellercloud](https://sellercloud.com) account: orders, profit and
loss, inventory, products, purchase orders, vendors, returns and warehouses.

> **Not yet tested against a live Sellercloud account.** It is built from Sellercloud's published REST API
> description and tested against a fake server that follows it. See [To check on a live account](#to-check-on-a-live-account).

## Run it

```bash
uv sync
```

```bash
SELLERCLOUD_TEAM=acme SELLERCLOUD_USERNAME=... SELLERCLOUD_PASSWORD=... uv run seller-cloud-mcp
```

It speaks MCP over stdio. One process serves one Sellercloud account.

| Variable | |
|---|---|
| `SELLERCLOUD_USERNAME`, `SELLERCLOUD_PASSWORD` | A Sellercloud employee. Create one for this, with view-only permissions. |
| `SELLERCLOUD_TEAM` | The team name used to sign in. The account's API server is looked up from it. |
| `SELLERCLOUD_API_URL` | The API server itself, e.g. `https://xx.api.sellercloud.com/rest`. Replaces the team name. |

## Tools

All names start with `sellercloud_`.

| Area | Tools |
|---|---|
| Orders | `list_orders`, `get_order`, `get_sales_summary` |
| Profit | `get_order_profit`, `get_profit_summary` |
| Products | `list_products`, `get_product_prices` |
| Inventory | `list_inventory`, `get_inventory_by_warehouse`, `get_stock_report` |
| Purchasing | `list_purchase_orders`, `get_purchase_order`, `list_vendors`, `list_vendor_products`, `list_shipping_containers` |
| Returns | `list_returns`, `get_returns_summary` |
| Reference | `list_warehouses`, `list_warehouse_transfers`, `list_companies`, `list_saved_views`, `get_saved_view` |

List and summary tools answer `{"data": [rows], ...}` with flat rows and the counts and warnings that say how far to
trust them.

## How it behaves

- **It can only read.** The client sends GET requests, plus two POSTs that change nothing: sign-in and
  `Orders/ProfitAndLoss`. The employee's permissions should still be view-only.
- **Summaries cover everything or refuse.** They read every matching record. Above `max_records` they return an error
  asking for a narrower period, never a partial total.
- **Currencies are never added together.** Every summary row has one currency. Returns are the exception:
  Sellercloud gives refunds without a currency.
- **Sales exclude** canceled, void, quote and shopping-cart orders unless asked for by status.
- **Orders without a profit figure are counted as missing**, not as zero profit.
- **Customer details are never returned**: no names, emails, phone numbers, street addresses or notes.
- **Speed**: Sellercloud returns 50 rows per call and allows 10,800 calls an hour. 5,000 orders take 100 calls, and
  profit adds another 100. At most four calls run at once.

## Use it from clio-idx

It follows the same pattern as `openai-ads-mcp`: a console command clio-idx installs and starts over stdio.

1. **`pyproject.toml`**: add `"seller-cloud-mcp"` to `dependencies` and pin it under `[tool.uv.sources]`:

   ```toml
   seller-cloud-mcp = { git = "https://github.com/gotrellis/seller-cloud-mcp", rev = "<commit>" }
   ```

2. **`api/models/connector.py`**: add `("sellercloud", "Sellercloud")` to `PLATFORM_CHOICES`, then `makemigrations`.
3. **`api/utils/mcp_config.py`**: add a `SELLERCLOUD_SUBPROCESS_URL` sentinel
   (`https://subprocess/seller-cloud-mcp`) to `SUBPROCESS_SENTINEL_URLS`, add `"sellercloud"` to `STDIO_PLATFORMS`
   and `FIXED_TOOL_PLATFORMS`, and build the environment:

   ```python
   def build_sellercloud_subprocess_env(connector: Connector) -> dict[str, str]:
       meta = connector.meta or {}
       if not connector.bearer_token or not meta.get("username") or not meta.get("team"):
           raise MCPConfigError(f"Sellercloud connector {connector.name!r} is missing its sign-in details.")
       return {
           "SELLERCLOUD_TEAM": meta["team"],
           "SELLERCLOUD_USERNAME": meta["username"],
           "SELLERCLOUD_PASSWORD": connector.bearer_token,
       }
   ```

4. **Start it** in both `create_mcp_server_config_from_connector` and `api/tasks/mcp.py::create_mcp_client`, with
   `"transport": "stdio"`, `"command": "seller-cloud-mcp"` and that environment.
5. **`api/services/mcp_tool_policy.py`**: add `"sellercloud": "sellercloud"` to `PLATFORM_TO_SERVER` and list all 22
   tools as `READ` in `TOOL_POLICY`.
6. **The connect form** in clio-idx and clio-fe, asking for team, username and password. `bearer_token` is a plain
   text column, and this is a password a person could sign in with, so decide how it should be stored first.
7. Work through clio-idx's `docs/mcp-dataset-onboarding-checklist.md`, which is mandatory there.

## To check on a live account

These could not be settled from Sellercloud's documentation:

- **Two-factor authentication**: whether an employee who has it can still sign in to the API.
- **Dates**: filters are sent as `MM/DD/YYYY HH:MM:SS`. Compare one day's order count with Sellercloud's own. The
  order and return summaries warn when dates come back outside the period, which would mean the filter was ignored.
- **Profit batches**: 50 orders are asked for at a time. The API documents no limit.
- **Totals**: compare one closed month of sales and profit with Sellercloud's own reports.

## Development

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

`tests/api_contract.json` holds the parameter and field names of the endpoints used here, taken from Sellercloud's
Swagger document (`https://<server>.api.sellercloud.com/rest/swagger/docs/v1`). Tests fail when the code uses a
name that is not in it. Add new endpoints there from the Swagger document, not from memory.
