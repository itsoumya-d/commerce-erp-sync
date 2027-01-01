# commerce-erp-sync

[![ci](https://github.com/itsoumya-d/commerce-erp-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/itsoumya-d/commerce-erp-sync/actions/workflows/ci.yml)

A tested reference architecture for ecommerce-to-ERP synchronization and social commerce creator attribution:

- **Product & Inventory Sync**: Normalize product, price and stock records across commerce platforms with stock reservation and idempotent duplicate delivery.
- **Social Commerce Creator Attribution**: Ingest affiliate sales events from TikTok Shop, Instagram, YouTube Shopping, Amazon, and Shopify with SHA-256 idempotency hashing.
- **Tiered Commission Settlement**: Calculate net payouts with volume-based bonus tiers (Gold/Platinum) and platform fee reconciliation.
- **Refund & Cancellation Rollbacks**: Transactional reversal handling that decrements creator balances and records audit settlements.
- **Dead-Letter Dispatch**: Fault-tolerant message routing with exponential backoff for failed webhook deliveries.
- **EDI, 3PL & Support Triage Diagnostics**: Multi-signal root-cause engine (`edi_support_diagnostics`) classifying overdue 3PL/EDI acknowledgements, warehouse ATP stock-ledger drift, API 429 throttling, duplicate/divergent webhook deliveries, and GST/VAT minor-unit rounding mismatches with deterministic escalation queues and customer resolution notes.
- **FastAPI Endpoints**: REST API covering product sync, order intake, affiliate sales ingestion, creator performance summaries, and `/api/v1/support/edi-triage`.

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

## Country Packs (`rules as of 2026-12-22`)

Commerce and tax rules are loaded explicitly from `packs/<country>/rules.json` via `load_country_pack(country="nz")` or `MultiCurrencyConfig.for_country(country)` with integer minor-unit calculations and pinned references in `sources.lock.json` (unknown countries raise `ValueError` instead of guessing).

| Country | Pack File | Base Currency | Rules Covered | Official Source |
|---|---|---|---|---|
| `nz` (default) | [packs/nz/rules.json](packs/nz/rules.json) | `NZD` | FX matrix, standard GST (`15%`) & zero-rated (`0%`), `NZ$60,000` registration threshold, `<= NZ$200` simplified taxable supply ceiling, `<= NZ$1,000` low-value imported goods threshold, `5`-working-day uninvited direct sales cooling-off | [IRD Charging GST](https://www.ird.govt.nz/gst/charging-gst), [IRD Low-Value Goods](https://www.ird.govt.nz/gst/gst-for-overseas-businesses/gst-on-low-value-imported-goods), [IRD Taxable Supply Info](https://www.ird.govt.nz/gst/tax-invoices-for-gst/how-tax-invoices-for-gst-work), [Consumer Protection NZ](https://www.consumerprotection.govt.nz/general-help/ways-to-buy-and-pay/telemarketing-and-door-to-door-sales) |
| `de` | [packs/de/rules.json](packs/de/rules.json) | `EUR` | Standard VAT (`19%`), reduced VAT (`7%`), 14-day consumer withdrawal (`BGB § 355`), `<= 250 EUR` small-invoice threshold (`UStDV § 33`) | [UStG § 12](https://www.gesetze-im-internet.de/ustg_1980/__12.html), [BGB § 355](https://www.gesetze-im-internet.de/bgb/__355.html), [UStDV § 33](https://www.gesetze-im-internet.de/ustdv_1980/__33.html) |
| `sg` | [packs/sg/rules.json](packs/sg/rules.json) | `SGD` | Prevailing GST (`9%`) & zero-rated (`0%`), `S$1,000,000` compulsory registration threshold, `<= S$1,000` simplified tax invoice ceiling (`30`-day issuance / `5`-year retention), `<= S$400` imported Low-Value Goods (air/post from GST-registered supplier) | [MAS Singapore Currency](https://www.mas.gov.sg/currency/singapore-currency), [IRAS Current GST Rates](https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/basics-of-gst/current-gst-rates), [IRAS Invoicing Customers](https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/basics-of-gst/invoicing-price-display-and-record-keeping/invoicing-customers), [IRAS Low-Value Goods](https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/consumers/gst-on-imported-low-value-goods), [IRAS GST Registration](https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/gst-registration-deregistration/do-i-need-to-register-for-gst) |
| `gb` | [packs/gb/rules.json](packs/gb/rules.json) | `GBP` | VAT standard (`20%`), reduced (`5%`), zero-rated (`0%`), `£90,000` compulsory registration threshold, `<= £250` simplified VAT invoice ceiling (Notice 700/21), `14`-day online/distance cancellation (`14` return / `14` refund), `<= £135` imported non-excise goods point-of-sale VAT | [GOV.UK VAT Rates](https://www.gov.uk/vat-rates), [GOV.UK Register for VAT](https://www.gov.uk/register-for-vat), [HMRC Notice 700/21](https://www.gov.uk/guidance/record-keeping-for-vat-notice-70021), [GOV.UK Accepting Returns](https://www.gov.uk/accepting-returns-and-giving-refunds), [GOV.UK Goods Sent From Abroad](https://www.gov.uk/goods-sent-from-abroad/tax-and-duty) |

```bash
ruff check . && pytest && PYTHONPATH=src python3 -c "from commerceerp.country_packs import benchmark_country_pack_rules; print(benchmark_country_pack_rules())"
```
Measured before -> after on the 22-case country-pack benchmark: `16/16` (NZ/DE/SG only; `gb` unsupported) -> `22/22` (`3` new GB worked test functions; GB minor-unit ledger residual `0` across 100 ops).

### Not covered yet
- NZ Customs HS-code-specific tariff/duty rate schedules, Customs Import Entry Transaction Fee (IETF) calculations above NZD 1,000, and NZ Peppol BIS Billing 3.0 eInvoicing XML schema validation are omitted until verified directly per tariff schedule.
- Cross-border EU One-Stop-Shop (OSS) VAT thresholds, VerpackG packaging registration weights, and PAngV base-unit pricing displays are not included yet and require verification against official German/EU regulatory publications before enforcement.
- Singapore Consumer Protection (Fair Trading) (Cancellation of Contracts) Regulations cooling-off periods, IRAS Overseas Vendor Registration (OVR) global-turnover + S$100,000 LVG dual thresholds, InvoiceNow phased mandate dates, and Beverage Container Return Scheme (BCRS) deposit exclusions are not yet included because those statutory texts were not directly ingested in this pack.
- United Kingdom Northern Ireland Windsor Framework dual VAT/customs rules, VAT Flat Rate Scheme sector percentages, Making Tax Digital (MTD) API submission schemas, and HMRC excise duty rates above/below £135 are not yet covered in `packs/gb/rules.json`.

Not legal or tax advice - check the official source.

## Master Data Governance, Hierarchy & RBAC Compliance

`MasterDataGovernanceEngine` enforces GS1/EAN-13 barcode check-digit & uniqueness validation, acyclic merchandise category hierarchies, dual-control RBAC role grants/revocations, and catalog compliance audits (`audit_compliance`).

```bash
ruff check . && pytest && PYTHONPATH=src python3 -c "from commerceerp.master_data import benchmark_master_data_governance; print(benchmark_master_data_governance())"
```
Measured before -> after on the 10-case governance suite: `0/10` unguarded baseline violations caught -> `10/10` governed (`6` new unit tests; total suite `32 passed`). Limits: in-memory catalog storage only without live ERP/SQL connectors.


## Combined Cloud Preflight & ERP Ledger Gate (`cloud-workspace-preflight`)
Together with `itsoumya-d/cloud-workspace-preflight`, deployments must pass both infrastructure security packs (`audit_workspace`) and `commerce-erp-sync` REST catalog/order/reconciliation checks (`GET /health`, `POST /products/sync`, `POST /orders`, `POST /reconcile`).
Run from `cloud-workspace-preflight`: `python3 integrations/commerce-erp-sync/run_example.py --commerce-url http://127.0.0.1:8000` (measured before -> after: `2 / 3 -> 3 / 3` rollout cases matched).


## Human-Gated Commerce Approvals (`surface-karya`)
Together with `itsoumya-d/surface-karya`, order automation workflows pair `commerce-erp-sync` REST catalog/order/reconciliation endpoints (`GET /health`, `POST /products/sync`, `POST /orders`, `POST /reconcile`) with `verify_output` human-approval UI cards.
Run from `surface-karya`: `python3 integrations/commerce-erp-sync/run_example.py --commerce-url http://127.0.0.1:8000` (measured before -> after: `1 / 3 -> 3 / 3` cases matched).

## License

MIT

## Semantic Attribution Gating (`entity-embed-eval`)
Together with [`itsoumya-d/entity-embed-eval`](https://github.com/itsoumya-d/entity-embed-eval), creator campaign entities are scored with `RepresentationEngine` before qualified sales settle over `POST /api/v1/affiliate/sales` (`6/10` un-gated -> `10/10` semantic-gated).
Run from `entity-embed-eval`: `python3 integrations/commerce-erp-sync/example.py`.

## Sourcing Document Ingestion Pipeline (`commerceerp.sourcing_doc_pipeline`)

After this, operations engineers can normalize structured CSV/table rows and unstructured vendor quote texts into idempotent, integer-cents `SourcingLineItem` records with row conservation (`rows_in == accepted + deduplicated + rejected`) and injected extractor error handling using one command:

```bash
python3 -m commerceerp.sourcing_doc_pipeline --eval && pytest tests/test_sourcing_doc_pipeline.py -v
```

Measured on the 8-record fixed suite: accept-all baseline **`2 / 8`** -> validated pipeline **`8 / 8`** (`2` accepted, `1` deduplicated, `5` rejected, `7 / 7` tests passing, zero new dependencies). Limits: uses regex fallback or injected `extractor` callbacks offline without live Excel/PDF binary parsers or ERP database connections.

## How it stays current

All `20` official statutory URLs in [`sources.lock.json`](sources.lock.json) (`nz`, `de`, `sg`, `gb`) are monitored daily by [`.github/workflows/watch.yml`](.github/workflows/watch.yml) using [`scripts/watch.py`](scripts/watch.py) (`schedule`: `15 6 * * *` UTC and `workflow_dispatch`).

- **Resilient checks:** Strips HTML markup, hashes normalized text lines with SHA-256 into `watch/latest.json`, writes `watch/<country>/<YYYY-MM-DD>.json` only when a hash changes, isolates per-URL fetch errors while keeping the prior hash, and always exits `0`.
- **Human approval:** When `watch/` changes, the workflow commits the snapshot and opens a `Source changed: <date>` issue for human review — it never edits `packs/*/rules.json` automatically.
- **Runtime staleness warnings:** `GET /api/v1/freshness` (backed by `check_source_freshness` in `src/commerceerp/source_freshness.py`) reads country and timezone from settings/env (`COMMERCE_COUNTRY`, `COMMERCE_TIMEZONE`, defaulting to `nz` and the system timezone) and reports warnings when a rule is older than its newest source change.
- **Offline tests:** `pytest tests/test_watch.py` (`0 / 6` before -> `6 / 6` passing after).
