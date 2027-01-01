from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .creator_attribution import (
    CommissionSettlement,
    CreatorAttributionEngine,
    CreatorSaleEvent,
    CreatorSummary,
)
from .edi_support_diagnostics import (
    EdiDocumentAck,
    StockLedgerSnapshot,
    SupportDiagnosticBatch,
    SupportDiagnosticsError,
    SyncDiagnosticEvent,
    diagnose_integration_incidents,
)
from .enterprise_architecture_planner import (
    AgentWorkflowSpec,
    ArchitecturePlanError,
    CloudNetworkControl,
    DataCloudTableSpec,
    EnterpriseDiscoveryBatch,
    IntegrationEndpoint,
    evaluate_enterprise_architecture,
)
from .pipeline import CommerceErpPipeline
from .shopify_migration import (
    MultiCurrencyConfig,
    ShopifyMigrationService,
)
from .source_freshness import check_source_freshness


class ProductSyncIn(BaseModel):
    source_system: str
    records: list[dict[str, Any]]


class ShopifyMigrationIn(BaseModel):
    products: list[dict[str, Any]]


class OrderIn(BaseModel):
    source_system: str = "shopify"
    order: dict[str, Any]


class ReconcileIn(BaseModel):
    erp: list[dict[str, Any]] = Field(default_factory=list)


class SupportTriageIn(BaseModel):
    tenant_id: str
    edi_acks: list[dict[str, Any]] = Field(default_factory=list)
    stock_snapshots: list[dict[str, Any]] = Field(default_factory=list)
    sync_events: list[dict[str, Any]] = Field(default_factory=list)


class ArchitectureDiscoveryIn(BaseModel):
    tenant_id: str
    integrations: list[dict[str, Any]] = Field(default_factory=list)
    network_controls: list[dict[str, Any]] = Field(default_factory=list)
    agent_workflows: list[dict[str, Any]] = Field(default_factory=list)
    data_tables: list[dict[str, Any]] = Field(default_factory=list)


def _summary(summary) -> dict[str, Any]:
    return {
        "source_system": summary.source_system,
        "received": summary.received,
        "created": summary.created,
        "updated": summary.updated,
        "unchanged": summary.unchanged,
        "rejected": summary.rejected,
        "dead_letters": [letter.__dict__ for letter in summary.dead_letters],
        "audit": [
            entry.__dict__ | {"at": entry.at.isoformat()} for entry in summary.audit
        ],
    }


def create_app(
    pipeline: CommerceErpPipeline | None = None,
    attribution_engine: CreatorAttributionEngine | None = None,
    currency_config: MultiCurrencyConfig | None = None,
) -> FastAPI:
    state = pipeline or CommerceErpPipeline()
    attribution = attribution_engine or CreatorAttributionEngine()
    currencies = currency_config or MultiCurrencyConfig()
    migration_service = ShopifyMigrationService(state, currencies)
    app = FastAPI(title="Commerce ERP Sync & Migration Engine", version="0.3.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/freshness")
    def freshness(country: str | None = None, tz: str | None = None) -> dict[str, Any]:
        try:
            return check_source_freshness(country=country, timezone=tz)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/products/sync")
    def sync_products(payload: ProductSyncIn) -> dict[str, Any]:
        return _summary(state.sync_products(payload.records, payload.source_system))

    @app.post("/orders")
    def create_order(payload: OrderIn) -> dict[str, Any]:
        order, errors = state.ingest_order(payload.order, payload.source_system)
        if order is None:
            raise HTTPException(status_code=422, detail={"errors": errors})
        return {
            "order_id": order.order_id,
            "status": order.status,
            "total": str(order.total()),
        }

    @app.post("/orders/{order_id}/cancel")
    def cancel_order(order_id: str) -> dict[str, Any]:
        if not state.cancel_order(order_id):
            raise HTTPException(status_code=404, detail="order not found")
        return {"order_id": order_id, "status": "cancelled"}

    @app.post("/reconcile")
    def reconcile(payload: ReconcileIn) -> dict[str, Any]:
        return {
            "discrepancies": [
                item.__dict__ for item in state.reconcile_erp(payload.erp)
            ]
        }

    @app.get("/audit")
    def audit() -> dict[str, Any]:
        return {
            "audit": [
                entry.__dict__ | {"at": entry.at.isoformat()} for entry in state.audit
            ]
        }

    # --- Social Commerce Creator Attribution & Commission APIs ---
    @app.post("/api/v1/affiliate/sales", response_model=CommissionSettlement)
    def ingest_creator_sale(payload: CreatorSaleEvent) -> CommissionSettlement:
        return attribution.ingest_sale_event(payload)

    @app.get(
        "/api/v1/affiliate/creators/{creator_id}/summary", response_model=CreatorSummary
    )
    def get_creator_summary(creator_id: str) -> CreatorSummary:
        return attribution.get_creator_summary(creator_id)

    @app.get("/api/v1/affiliate/dead-letters")
    def get_dead_letters() -> dict[str, list[dict[str, Any]]]:
        return {"dead_letters": attribution.dead_letters}

    # --- Shopify Migration & Multi-Currency Catalogue APIs ---
    @app.post("/api/v1/migration/shopify/products")
    def migrate_shopify_products(payload: ShopifyMigrationIn) -> dict[str, Any]:
        report = migration_service.import_products(payload.products)
        return {
            "total_received": report.total_received,
            "products_imported": report.products_imported,
            "variants_mapped": report.variants_mapped,
            "errors": report.errors,
            "multi_currency_summary": report.multi_currency_summary,
        }

    @app.get("/api/v1/catalogue/multi-currency/{sku}")
    def get_multi_currency_product(sku: str) -> dict[str, Any]:
        product = state.products.get(sku)
        if product is None:
            raise HTTPException(status_code=404, detail="product not found")
        prices: dict[str, str] = {}
        for curr in currencies.exchange_rates:
            prices[curr] = f"{currencies.get_price(sku, product.price, curr):.2f}"
        return {
            "sku": product.sku,
            "name": product.name,
            "stock": product.stock,
            "base_price_nzd": str(product.price),
            "multi_currency_prices": prices,
        }

    @app.post("/api/v1/support/edi-triage")
    def support_edi_triage(payload: SupportTriageIn) -> dict[str, Any]:
        try:
            batch = SupportDiagnosticBatch(
                tenant_id=payload.tenant_id,
                edi_acks=tuple(EdiDocumentAck(**row) for row in payload.edi_acks),
                stock_snapshots=tuple(
                    StockLedgerSnapshot(**row) for row in payload.stock_snapshots
                ),
                sync_events=tuple(
                    SyncDiagnosticEvent(**row) for row in payload.sync_events
                ),
            )
            report = diagnose_integration_incidents(batch)
        except (SupportDiagnosticsError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "tenant_id": report.tenant_id,
            "total_checked": report.total_checked,
            "by_severity": report.by_severity,
            "findings": [f.__dict__ for f in report.findings],
        }

    @app.post("/api/v1/architecture/discover")
    def architecture_discover(payload: ArchitectureDiscoveryIn) -> dict[str, Any]:
        try:
            batch = EnterpriseDiscoveryBatch(
                tenant_id=payload.tenant_id,
                integrations=tuple(IntegrationEndpoint(**r) for r in payload.integrations),
                network_controls=tuple(
                    CloudNetworkControl(
                        **{
                            **r,
                            "public_cidr_blocks": tuple(r.get("public_cidr_blocks", ())),
                        }
                    )
                    for r in payload.network_controls
                ),
                agent_workflows=tuple(
                    AgentWorkflowSpec(
                        **{
                            **r,
                            "mutating_tools": tuple(r.get("mutating_tools", ())),
                            "human_approval_nodes": tuple(r.get("human_approval_nodes", ())),
                        }
                    )
                    for r in payload.agent_workflows
                ),
                data_tables=tuple(
                    DataCloudTableSpec(
                        **{
                            **r,
                            "partitioned_by": tuple(r.get("partitioned_by", ())),
                        }
                    )
                    for r in payload.data_tables
                ),
            )
            report = evaluate_enterprise_architecture(batch)
        except (ArchitecturePlanError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "tenant_id": report.tenant_id,
            "overall_readiness_score": report.overall_readiness_score,
            "readiness_tier": report.readiness_tier,
            "by_severity": report.by_severity,
            "total_checked": report.total_checked,
            "estimated_annual_hours_saved": report.estimated_annual_hours_saved,
            "findings": [f.__dict__ for f in report.findings],
            "to_be_recommendations": list(report.to_be_recommendations),
        }

    return app


app = create_app()
