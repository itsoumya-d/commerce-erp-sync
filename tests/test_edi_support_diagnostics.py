"""Tests for EDI, 3PL, stock-ledger drift, and API sync support diagnostics."""

import pytest
from fastapi.testclient import TestClient

from commerceerp.api import create_app
from commerceerp.edi_support_diagnostics import (
    EdiDocumentAck,
    StockLedgerSnapshot,
    SupportDiagnosticBatch,
    SupportDiagnosticsError,
    SyncDiagnosticEvent,
    diagnose_integration_incidents,
    run_support_diagnostics_benchmark,
)


def test_diagnose_normal_clean_batch_emits_zero_findings():
    batch = SupportDiagnosticBatch(
        tenant_id="tenant-nz-01",
        edi_acks=(EdiDocumentAck("DESADV-1", "DESADV", "3PL-AKL", elapsed_minutes=15, ack_sla_minutes=30, acknowledged=True),),
        stock_snapshots=(StockLedgerSnapshot("SKU-1", "WH-AKL", erp_on_hand=20, reserved=5, channel_available=15),),
        sync_events=(
            SyncDiagnosticEvent(
                event_id="ORD-100",
                channel="shopify",
                http_status=200,
                idempotency_key="idem-100",
                payload_hash="sha-a",
                order_total_minor=11500,
                erp_total_minor=11501,
                tax_tolerance_minor=1,
            ),
        ),
    )
    report = diagnose_integration_incidents(batch)
    assert report.total_checked == 3
    assert report.findings == ()
    assert report.by_severity == {"critical": 0, "high": 0, "medium": 0, "low": 0}


def test_diagnose_validation_errors_reject_malformed_inputs():
    with pytest.raises(SupportDiagnosticsError):
        diagnose_integration_incidents(SupportDiagnosticBatch(tenant_id=""))
    with pytest.raises(SupportDiagnosticsError):
        diagnose_integration_incidents(
            SupportDiagnosticBatch(
                tenant_id="t1",
                edi_acks=(EdiDocumentAck("DOC-1", "DESADV", "3PL-1", elapsed_minutes=-1),),
            )
        )
    with pytest.raises(SupportDiagnosticsError):
        diagnose_integration_incidents(
            SupportDiagnosticBatch(
                tenant_id="t1",
                stock_snapshots=(StockLedgerSnapshot("SKU-1", "WH-1", erp_on_hand=-2, reserved=0, channel_available=0),),
            )
        )
    with pytest.raises(SupportDiagnosticsError):
        diagnose_integration_incidents(
            SupportDiagnosticBatch(
                tenant_id="t1",
                sync_events=(SyncDiagnosticEvent("E-1", "shopify", http_status=999, idempotency_key="k", payload_hash="h"),),
            )
        )


def test_diagnose_boundaries_edi_sla_and_tax_tolerance():
    at_sla_boundary = SupportDiagnosticBatch(
        tenant_id="t-bound",
        edi_acks=(EdiDocumentAck("DOC-EQ", "ORDERS", "3PL-1", elapsed_minutes=30, ack_sla_minutes=30, acknowledged=False),),
        sync_events=(
            SyncDiagnosticEvent(
                "EV-EQ", "shopify", 200, "k1", "h1", order_total_minor=10000, erp_total_minor=10001, tax_tolerance_minor=1
            ),
        ),
    )
    assert diagnose_integration_incidents(at_sla_boundary).findings == ()

    one_over_boundary = SupportDiagnosticBatch(
        tenant_id="t-bound",
        edi_acks=(EdiDocumentAck("DOC-OVER", "ORDERS", "3PL-1", elapsed_minutes=31, ack_sla_minutes=30, acknowledged=False),),
        sync_events=(
            SyncDiagnosticEvent(
                "EV-OVER", "shopify", 200, "k2", "h2", order_total_minor=10000, erp_total_minor=10002, tax_tolerance_minor=1
            ),
        ),
    )
    findings = diagnose_integration_incidents(one_over_boundary).findings
    assert [f.category for f in findings] == ["edi_ack_timeout", "tax_rounding_mismatch"]


def test_diagnose_detects_drift_429_and_divergent_webhook_duplicate():
    batch = SupportDiagnosticBatch(
        tenant_id="t-ops",
        stock_snapshots=(StockLedgerSnapshot("SKU-9", "WH-WLG", erp_on_hand=5, reserved=3, channel_available=4),),
        sync_events=(
            SyncDiagnosticEvent("EV-RATE", "shopify", 429, "k-rate", "h-r", retry_after_seconds=60),
            SyncDiagnosticEvent("EV-DUP-1", "woo", 200, "k-dup", "hash-v1"),
            SyncDiagnosticEvent("EV-DUP-2", "woo", 200, "k-dup", "hash-v2"),
        ),
    )
    report = diagnose_integration_incidents(batch)
    cats = {f.category for f in report.findings}
    assert cats == {"stock_ledger_drift", "rate_limit_exhausted", "webhook_duplicate_delivery"}
    assert report.by_severity["critical"] == 1
    assert report.by_severity["high"] == 2


def test_api_support_edi_triage_endpoint_normal_and_error():
    client = TestClient(create_app())
    ok = client.post(
        "/api/v1/support/edi-triage",
        json={
            "tenant_id": "merchant-nz",
            "edi_acks": [{"document_id": "DESADV-7", "doc_type": "DESADV", "partner_code": "3PL-AKL", "elapsed_minutes": 95}],
            "stock_snapshots": [{"sku": "SKU-7", "warehouse_code": "WH-1", "erp_on_hand": 10, "reserved": 2, "channel_available": 10}],
            "sync_events": [],
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["total_checked"] == 2
    assert len(body["findings"]) == 2
    assert body["findings"][0]["category"] == "edi_ack_timeout"

    bad = client.post("/api/v1/support/edi-triage", json={"tenant_id": " ", "edi_acks": []})
    assert bad.status_code == 422


def test_support_diagnostics_benchmark_beats_naive_5xx_baseline():
    bench = run_support_diagnostics_benchmark()
    assert bench["total_scenarios"] == 10
    assert bench["baseline_naive_5xx_caught"] <= 2
    assert bench["diagnosed_caught"] == 10
