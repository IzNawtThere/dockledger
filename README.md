# DockLedger

**Open-source, rollback-safe supplier invoice OCR, multi-bill landed cost allocation, and weighted-average inventory sync for Shopify (MIT License).**

Built as a transparent, self-hosted alternative for the post-Stocky gap: drop a messy factory invoice PDF plus separate ocean/air freight and customs duty bills, verify every penny deterministically, preview the exact Shopify inventory & margin diff, and sync with **1-click transactional rollback**.

## Core Capabilities
- **Claude extracts; deterministic `Decimal` math calculates.** Every invoice line and grand total is reconciled before anything touches Shopify (flags even `$0.01` OCR mismatches).
- **Exact penny allocation (Hamilton largest-remainder).** Split multi-currency freight, customs duty, and brokerage by **Value, Weight, Quantity, or Equal** so `sum(allocated_cents) == total_charge_cents`.
- **Retroactive cost-only mode.** When a customs or freight bill arrives 3 weeks after physical receiving, update Weighted Average Cost (WAC) without doubling stock counts.
- **Drift-safe additive sync + 1-click rollback.** Uses Shopify GraphQL `inventoryAdjustQuantities` (never absolute stock overwrites) and stores a pre-sync SQLite snapshot so any batch can be reversed cleanly while preserving live customer orders.
- **Supplier SKU Memory.** Maps vendor part numbers and carton pack sizes (`6 pcs/ctn`, `50 pks/ctn`) once and auto-matches future invoices.

## Quick Start (Zero External Dependencies)

```bash
git clone https://github.com/IzNawtThere/dockledger.git
cd dockledger
python3 -m dockledger serve
```

Open:
- **http://127.0.0.1:8765/** — Overview + Free Landed Cost Calculator (`/calculator`)
- **http://127.0.0.1:8765/vs-stocky** — Comparison vs Stocky & Enterprise ERPs
- **http://127.0.0.1:8765/app** — Receiving Workbench (click **Load 3-Doc Sample Packet**)

## Optional: Connect Your Own Claude API Key & Shopify Dev Store

```bash
export ANTHROPIC_API_KEY=<paste-your-key-here>
export SHOPIFY_SHOP_DOMAIN=<your-store>.myshopify.com
export SHOPIFY_ADMIN_TOKEN=<paste-your-token-here>
export SHOPIFY_LOCATION_ID=gid://shopify/Location/<id>
python3 -m dockledger serve
```

## Running the Test Suite

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
