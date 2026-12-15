"""Deterministic support triage diagnostics for EDI, 3PL, and inventory sync."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class SupportDiagnosticsError(ValueError):
    """Raised when support diagnostic batch inputs are malformed or missing."""


@dataclass(frozen=True)
class EdiDocumentAck:
    """EDI / 3PL document transmission and acknowledgement record."""

    document_id: str
    doc_type: str
    partner_code: str
    elapsed_minutes: int
    ack_sla_minutes: int = 30
    acknowledged: bool = False


@dataclass(frozen=True)
class StockLedgerSnapshot:
    """Multi-channel inventory balance snapshot across warehouse ERP and storefront."""

    sku: str
    warehouse_code: str
    erp_on_hand: int
    reserved: int
    channel_available: int


@dataclass(frozen=True)
class SyncDiagnosticEvent:
    """API / webhook sync event observed between commerce channels and ERP."""

    event_id: str
    channel: str
    http_status: int
    idempotency_key: str
    payload_hash: str
    retry_after_seconds: int = 0
    order_total_minor: int | None = None
    erp_total_minor: int | None = None
    tax_tolerance_minor: int = 1


@dataclass(frozen=True)
class SupportDiagnosticBatch:
    """Validated bundle of EDI acknowledgements, stock snapshots, and sync events."""

    tenant_id: str
    edi_acks: tuple[EdiDocumentAck, ...] = ()
    stock_snapshots: tuple[StockLedgerSnapshot, ...] = ()
    sync_events: tuple[SyncDiagnosticEvent, ...] = ()


@dataclass(frozen=True)
class TriageFinding:
    """Structured root-cause finding with severity, queue routing, and playbook action."""

    category: str
    severity: str
    reference: str
    escalation_queue: str
    detail: str
    remediation: str
    customer_note: str


@dataclass(frozen=True)
class TriageReport:
    """Summary of triaged incidents and priority routing across a diagnostic batch."""

    tenant_id: str
    total_checked: int
    findings: tuple[TriageFinding, ...] = field(default_factory=tuple)

    @property
    def by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        for finding in self.findings:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
        return counts


def validate_diagnostic_batch(batch: SupportDiagnosticBatch) -> None:
    """Ensure diagnostic batch identifiers and numeric fields obey structural bounds."""
    if not batch.tenant_id or not batch.tenant_id.strip():
        raise SupportDiagnosticsError("tenant_id is required")
    for ack in batch.edi_acks:
        if not ack.document_id.strip() or not ack.partner_code.strip():
            raise SupportDiagnosticsError("EDI document_id and partner_code are required")
        if ack.elapsed_minutes < 0 or ack.ack_sla_minutes <= 0:
            raise SupportDiagnosticsError(
                f"invalid EDI timing bounds on {ack.document_id}"
            )
    for snap in batch.stock_snapshots:
        if not snap.sku.strip() or not snap.warehouse_code.strip():
            raise SupportDiagnosticsError("stock snapshot sku and warehouse_code are required")
        if snap.erp_on_hand < 0 or snap.reserved < 0:
            raise SupportDiagnosticsError(f"negative on_hand/reserved on {snap.sku}")
    for ev in batch.sync_events:
        if not ev.event_id.strip() or not ev.channel.strip():
            raise SupportDiagnosticsError("sync event_id and channel are required")
        if not (100 <= ev.http_status <= 599):
            raise SupportDiagnosticsError(f"invalid http_status on {ev.event_id}")
        if ev.tax_tolerance_minor < 0:
            raise SupportDiagnosticsError(f"negative tax_tolerance_minor on {ev.event_id}")


def _check_edi_acks(acks: tuple[EdiDocumentAck, ...]) -> list[TriageFinding]:
    findings: list[TriageFinding] = []
    for ack in acks:
        if not ack.acknowledged and ack.elapsed_minutes > ack.ack_sla_minutes:
            overdue = ack.elapsed_minutes - ack.ack_sla_minutes
            severity = "critical" if ack.elapsed_minutes >= ack.ack_sla_minutes * 3 else "high"
            findings.append(
                TriageFinding(
                    category="edi_ack_timeout",
                    severity=severity,
                    reference=ack.document_id,
                    escalation_queue="l2_integrations",
                    detail=(
                        f"{ack.doc_type} to 3PL partner {ack.partner_code} unacknowledged "
                        f"for {ack.elapsed_minutes}m (SLA {ack.ack_sla_minutes}m, +{overdue}m overdue)"
                    ),
                    remediation=(
                        "Verify AS2/SFTP endpoint health and replay pending EDI envelope "
                        "without altering sequence control numbers."
                    ),
                    customer_note=(
                        f"We detected a {overdue}-minute 3PL acknowledgement delay on document "
                        f"{ack.document_id} with partner {ack.partner_code} and triggered an integration replay."
                    ),
                )
            )
    return findings


def _check_stock_snapshots(snaps: tuple[StockLedgerSnapshot, ...]) -> list[TriageFinding]:
    findings: list[TriageFinding] = []
    for snap in snaps:
        expected_atp = snap.erp_on_hand - snap.reserved
        drift = snap.channel_available - expected_atp
        if expected_atp < 0 or drift != 0:
            severity = "critical" if (expected_atp < 0 or snap.channel_available > snap.erp_on_hand) else "high"
            findings.append(
                TriageFinding(
                    category="stock_ledger_drift",
                    severity=severity,
                    reference=f"{snap.warehouse_code}:{snap.sku}",
                    escalation_queue="l2_inventory_ledger",
                    detail=(
                        f"Warehouse {snap.warehouse_code} SKU {snap.sku}: "
                        f"expected ATP={expected_atp} (on_hand={snap.erp_on_hand}, reserved={snap.reserved}), "
                        f"channel_available={snap.channel_available} (drift={drift:+d})"
                    ),
                    remediation=(
                        "Run stock-level push reconciliation from ERP ledger to channel and inspect "
                        "unreleased open allocations."
                    ),
                    customer_note=(
                        f"We reconciled SKU {snap.sku} in {snap.warehouse_code} where storefront availability "
                        f"({snap.channel_available}) diverged from ERP available-to-promise ({expected_atp})."
                    ),
                )
            )
    return findings


def _check_sync_events(events: tuple[SyncDiagnosticEvent, ...]) -> list[TriageFinding]:
    findings: list[TriageFinding] = []
    seen_keys: dict[tuple[str, str], str] = {}
    for ev in events:
        if ev.http_status == 429 or ev.retry_after_seconds > 0:
            findings.append(
                TriageFinding(
                    category="rate_limit_exhausted",
                    severity="high" if ev.retry_after_seconds >= 60 else "medium",
                    reference=ev.event_id,
                    escalation_queue="l2_integrations",
                    detail=(
                        f"{ev.channel} returned HTTP {ev.http_status} with "
                        f"retry_after={ev.retry_after_seconds}s"
                    ),
                    remediation=(
                        "Throttle connector batch concurrency and apply jittered backoff "
                        f">= {max(ev.retry_after_seconds, 5)}s."
                    ),
                    customer_note=(
                        f"Channel sync event {ev.event_id} encountered API rate limiting on {ev.channel}; "
                        "automatic retry scheduling has been adjusted."
                    ),
                )
            )
        elif ev.http_status >= 500:
            findings.append(
                TriageFinding(
                    category="upstream_server_error",
                    severity="high",
                    reference=ev.event_id,
                    escalation_queue="l2_integrations",
                    detail=f"{ev.channel} failed with HTTP {ev.http_status}",
                    remediation="Capture payload in dead-letter queue and re-drive once upstream recovers.",
                    customer_note=(
                        f"Sync event {ev.event_id} hit a transient {ev.channel} server error (HTTP {ev.http_status}) "
                        "and is queued for safe replay."
                    ),
                )
            )

        dedup_key = (ev.channel, ev.idempotency_key)
        if ev.idempotency_key:
            prior_hash = seen_keys.get(dedup_key)
            if prior_hash is not None:
                severity = "critical" if prior_hash != ev.payload_hash else "medium"
                kind = "divergent payload" if prior_hash != ev.payload_hash else "identical replay"
                findings.append(
                    TriageFinding(
                        category="webhook_duplicate_delivery",
                        severity=severity,
                        reference=ev.event_id,
                        escalation_queue="l1_support_playbook" if severity == "medium" else "l2_integrations",
                        detail=(
                            f"{ev.channel} re-delivered idempotency_key={ev.idempotency_key} ({kind})"
                        ),
                        remediation=(
                            "Confirm deduplication ledger suppressed duplicate stock/invoice mutation; "
                            "inspect source webhook signature logs if payload changed."
                        ),
                        customer_note=(
                            f"Duplicate webhook delivery detected for key {ev.idempotency_key} on {ev.channel}; "
                            "no duplicate inventory deduction is permitted."
                        ),
                    )
                )
            else:
                seen_keys[dedup_key] = ev.payload_hash

        if ev.order_total_minor is not None and ev.erp_total_minor is not None:
            diff = abs(ev.order_total_minor - ev.erp_total_minor)
            if diff > ev.tax_tolerance_minor:
                findings.append(
                    TriageFinding(
                        category="tax_rounding_mismatch",
                        severity="high" if diff >= 100 else "medium",
                        reference=ev.event_id,
                        escalation_queue="l1_support_playbook",
                        detail=(
                            f"{ev.channel} order_total={ev.order_total_minor} minor vs "
                            f"ERP total={ev.erp_total_minor} minor (diff={diff} > tolerance={ev.tax_tolerance_minor})"
                        ),
                        remediation=(
                            "Verify tax-inclusive vs tax-exclusive line mapping and currency rounding rule "
                            "against the country tax pack."
                        ),
                        customer_note=(
                            f"Order {ev.event_id} shows a {diff}-minor-unit tax/rounding variance between "
                            f"{ev.channel} and ERP totals; tax mapping settings are flagged for review."
                        ),
                    )
                )
    return findings


def diagnose_integration_incidents(batch: SupportDiagnosticBatch) -> TriageReport:
    """Validate telemetry inputs and emit ranked root-cause triage findings."""
    validate_diagnostic_batch(batch)
    findings: list[TriageFinding] = []
    findings.extend(_check_edi_acks(batch.edi_acks))
    findings.extend(_check_stock_snapshots(batch.stock_snapshots))
    findings.extend(_check_sync_events(batch.sync_events))
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda item: (rank.get(item.severity, 9), item.category, item.reference))
    total_checked = len(batch.edi_acks) + len(batch.stock_snapshots) + len(batch.sync_events)
    return TriageReport(
        tenant_id=batch.tenant_id,
        total_checked=total_checked,
        findings=tuple(findings),
    )


def run_support_diagnostics_benchmark() -> dict[str, Any]:
    """Benchmark naive HTTP-5xx-only error alerting vs full multi-signal diagnostics."""
    scenarios = [
        SupportDiagnosticBatch(
            tenant_id="bench-1",
            edi_acks=(EdiDocumentAck("DESADV-101", "DESADV", "3PL-AKL", 95, 30, False),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-2",
            edi_acks=(EdiDocumentAck("ORDERS-102", "ORDERS", "3PL-MEL", 31, 30, False),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-3",
            stock_snapshots=(StockLedgerSnapshot("SKU-A", "WH-NZ", 10, 4, 9),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-4",
            stock_snapshots=(StockLedgerSnapshot("SKU-B", "WH-NZ", 3, 5, 0),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-5",
            sync_events=(SyncDiagnosticEvent("EV-1", "shopify", 429, "k1", "h1", retry_after_seconds=60),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-6",
            sync_events=(
                SyncDiagnosticEvent("EV-2A", "shopify", 200, "k2", "h2"),
                SyncDiagnosticEvent("EV-2B", "shopify", 200, "k2", "h2"),
            ),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-7",
            sync_events=(
                SyncDiagnosticEvent("EV-3A", "woo", 200, "k3", "h3a"),
                SyncDiagnosticEvent("EV-3B", "woo", 200, "k3", "h3b"),
            ),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-8",
            sync_events=(
                SyncDiagnosticEvent("EV-4", "xero", 200, "k4", "h4", order_total_minor=11500, erp_total_minor=11620),
            ),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-9",
            sync_events=(SyncDiagnosticEvent("EV-5", "amazon", 503, "k5", "h5"),),
        ),
        SupportDiagnosticBatch(
            tenant_id="bench-10",
            edi_acks=(EdiDocumentAck("INVRPT-103", "INVRPT", "3PL-SYD", 120, 30, False),),
            stock_snapshots=(StockLedgerSnapshot("SKU-C", "WH-AU", 50, 10, 45),),
        ),
    ]

    naive_5xx_caught = 0
    diagnosed_caught = 0
    for batch in scenarios:
        if any(ev.http_status >= 500 for ev in batch.sync_events):
            naive_5xx_caught += 1
        if diagnose_integration_incidents(batch).findings:
            diagnosed_caught += 1

    return {
        "total_scenarios": len(scenarios),
        "baseline_naive_5xx_caught": naive_5xx_caught,
        "diagnosed_caught": diagnosed_caught,
    }
