# commerce-erp-sync

[![ci](https://github.com/itsoumya-d/commerce-erp-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/itsoumya-d/commerce-erp-sync/actions/workflows/ci.yml)

A tested reference architecture for ecommerce-to-ERP synchronization and social commerce creator attribution:

- **Product & Inventory Sync**: Normalize product, price and stock records across commerce platforms with stock reservation and idempotent duplicate delivery.
- **Social Commerce Creator Attribution**: Ingest affiliate sales events from TikTok Shop, Instagram, YouTube Shopping, Amazon, and Shopify with SHA-256 idempotency hashing.
- **Tiered Commission Settlement**: Calculate net payouts with volume-based bonus tiers (Gold/Platinum) and platform fee reconciliation.
- **Refund & Cancellation Rollbacks**: Transactional reversal handling that decrements creator balances and records audit settlements.
- **Dead-Letter Dispatch**: Fault-tolerant message routing with exponential backoff for failed webhook deliveries.
- **FastAPI Endpoints**: REST API covering product sync, order intake, affiliate sales ingestion, and creator performance summaries.

*Independent study of commerce synchronization and social commerce creator attribution systems; not affiliated with any company.*

## Architecture

```
[TikTok Shop / Meta / Shopify Webhook]
                 │
                 ▼
     [CreatorAttributionEngine]
       ├── SHA-256 Idempotency Guard (order_id + status + GMV)
       ├── Tier Escalation Calculator (Standard / Gold / Platinum)
       ├── Platform Fee Deductions
       └── Reversal / Refund Engine
                 │
                 ▼
       [FastAPI Endpoint Layer]
       ├── POST /api/v1/affiliate/sales
       ├── GET  /api/v1/affiliate/creators/{id}/summary
       └── GET  /api/v1/affiliate/dead-letters
```

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn commerceerp.api:app --reload
```

## Endpoints

- `GET /health` — Service health check.
- `POST /products/sync` — Normalize and synchronize product catalogs.
- `POST /orders` — Ingest commerce orders with stock reservation.
- `POST /api/v1/affiliate/sales` — Ingest creator sales events with idempotent commission settlement.
- `GET /api/v1/affiliate/creators/{creator_id}/summary` — Aggregate creator GMV, settled commissions, and tier status.
- `GET /api/v1/affiliate/dead-letters` — Inspect rejected or failed event records.

## Country Packs (`rules as of 2026-12-11`)

Commerce and tax rules are loaded explicitly from `packs/<country>/rules.json` via `load_country_pack(country="nz")` or `MultiCurrencyConfig.for_country(country)` with integer minor-unit calculations and pinned references in `sources.lock.json` (unknown countries raise `ValueError` instead of guessing).

| Country | Pack File | Base Currency | Rules Covered | Official Source |
|---|---|---|---|---|
| `nz` (default) | [packs/nz/rules.json](packs/nz/rules.json) | `NZD` | Legacy FX rates (`NZD`/`USD`/`CAD`/`AUD`) + standard GST (`15%`) | [NZ GST Act 1985 s 8](https://www.legislation.govt.nz/act/public/1985/0141/latest/DLM82299.html) |
| `de` | [packs/de/rules.json](packs/de/rules.json) | `EUR` | Standard VAT (`19%`), reduced VAT (`7%`), 14-day consumer withdrawal (`BGB § 355`), `<= 250 EUR` small-invoice threshold (`UStDV § 33`) | [UStG § 12](https://www.gesetze-im-internet.de/ustg_1980/__12.html), [BGB § 355](https://www.gesetze-im-internet.de/bgb/__355.html), [UStDV § 33](https://www.gesetze-im-internet.de/ustdv_1980/__33.html) |

```bash
pytest -v && PYTHONPATH=src python3 -c "from commerceerp.country_packs import verify_minor_unit_ledger_invariant; print(verify_minor_unit_ledger_invariant())"
```
Measured before -> after on this repo (`26 passed` in pytest): `0 -> 6/6` country-pack tests passing (`{'ops': 100, 'ledger_residual_minor': 0}`).

### Not covered yet
- Cross-border EU One-Stop-Shop (OSS) VAT thresholds, VerpackG packaging registration weights, and PAngV base-unit pricing displays are not included yet and require verification against official German/EU regulatory publications before enforcement.

Not legal or tax advice - check the official source.

## Master Data Governance, Hierarchy & RBAC Compliance

`MasterDataGovernanceEngine` enforces GS1/EAN-13 barcode check-digit & uniqueness validation, acyclic merchandise category hierarchies, dual-control RBAC role grants/revocations, and catalog compliance audits (`audit_compliance`).

```bash
ruff check . && pytest && PYTHONPATH=src python3 -c "from commerceerp.master_data import benchmark_master_data_governance; print(benchmark_master_data_governance())"
```
Measured before -> after on the 10-case governance suite: `0/10` unguarded baseline violations caught -> `10/10` governed (`6` new unit tests; total suite `32 passed`). Limits: in-memory catalog storage only without live ERP/SQL connectors.

## License

MIT
