"""Deterministic enterprise integration, cloud security, and AI-agent discovery planner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class ArchitecturePlanError(ValueError):
    """Raised when enterprise architecture discovery inputs are malformed."""


_SUPPORTED_PROTOCOLS = frozenset(
    {"rest_json", "soap_wsdl", "sftp", "webhook", "iceberg_cdc", "graphql"}
)
_SUPPORTED_AUTH = frozenset({"oauth2", "mtls", "api_key", "static_basic", "none"})
_SENSITIVE_CLOUDS = frozenset({"aws", "gcp", "azure"})
_STRONG_TLS = frozenset({"1.2", "1.3"})
_ORCHESTRATORS = frozenset({"langgraph", "low_code", "custom_dag"})
_TABLE_FORMATS = frozenset({"apache_iceberg", "parquet", "csv", "delta"})
_EVOLUTION_MODES = frozenset({"strict", "compatible", "uncontrolled"})
_SEVERITY_WEIGHTS = {"critical": 22, "high": 14, "medium": 7, "low": 3}


@dataclass(frozen=True)
class IntegrationEndpoint:
    """Enterprise integration contract audited during as-is discovery."""

    endpoint_id: str
    protocol: str
    auth_mode: str
    tls_version: str = "1.3"
    p95_latency_ms: int = 120
    sla_target_ms: int = 500
    encryption_at_rest: bool = True
    schema_validated: bool = True
    legacy_soap_operations: int = 0


@dataclass(frozen=True)
class CloudNetworkControl:
    """Cloud VPC, IAM, PKI, and perimeter control posture."""

    control_id: str
    cloud_provider: str
    vpc_isolated: bool = True
    public_cidr_blocks: tuple[str, ...] = ()
    tls_min_version: str = "1.3"
    iam_least_privilege: bool = True
    pki_rotation_days: int = 30
    waf_enabled: bool = True


@dataclass(frozen=True)
class AgentWorkflowSpec:
    """Agentic or low-code extensibility workflow specification."""

    workflow_id: str
    orchestrator: str
    max_steps: int
    mutating_tools: tuple[str, ...] = ()
    human_approval_nodes: tuple[str, ...] = ()
    fallback_node: str | None = None
    deterministic_tool_allowlist: bool = True
    pii_redaction_enabled: bool = True


@dataclass(frozen=True)
class DataCloudTableSpec:
    """Analytical data-core / lakehouse table governance specification."""

    table_name: str
    table_format: str
    partitioned_by: tuple[str, ...] = ()
    snapshot_retention_days: int = 30
    schema_evolution_mode: str = "compatible"
    row_level_security: bool = True


@dataclass(frozen=True)
class EnterpriseDiscoveryBatch:
    """Validated enterprise discovery payload across integration, cloud, agent, and data layers."""

    tenant_id: str
    integrations: tuple[IntegrationEndpoint, ...] = ()
    network_controls: tuple[CloudNetworkControl, ...] = ()
    agent_workflows: tuple[AgentWorkflowSpec, ...] = ()
    data_tables: tuple[DataCloudTableSpec, ...] = ()


@dataclass(frozen=True)
class ArchitectureFinding:
    """Actionable as-is finding with target to-be remediation."""

    finding_id: str
    domain: str
    severity: str
    target: str
    rule_code: str
    title: str
    remediation: str
    estimated_annual_hours_saved: int


@dataclass(frozen=True)
class EnterpriseArchitectureReport:
    """Executive and technical architecture readiness report."""

    tenant_id: str
    overall_readiness_score: int
    readiness_tier: str
    by_severity: dict[str, int]
    total_checked: int
    estimated_annual_hours_saved: int
    findings: tuple[ArchitectureFinding, ...]
    to_be_recommendations: tuple[str, ...]


def _validate_batch(batch: EnterpriseDiscoveryBatch) -> None:
    if not batch.tenant_id or not batch.tenant_id.strip():
        raise ArchitecturePlanError("tenant_id must be a non-empty string")
    total = (
        len(batch.integrations)
        + len(batch.network_controls)
        + len(batch.agent_workflows)
        + len(batch.data_tables)
    )
    if total == 0:
        raise ArchitecturePlanError("at least one architecture artifact is required")
    for ep in batch.integrations:
        if not ep.endpoint_id.strip():
            raise ArchitecturePlanError("endpoint_id must not be blank")
        if ep.protocol not in _SUPPORTED_PROTOCOLS:
            raise ArchitecturePlanError(f"unsupported protocol: {ep.protocol}")
        if ep.auth_mode not in _SUPPORTED_AUTH:
            raise ArchitecturePlanError(f"unsupported auth_mode: {ep.auth_mode}")
        if ep.p95_latency_ms < 0 or ep.sla_target_ms <= 0:
            raise ArchitecturePlanError("latency values must be non-negative and sla_target_ms > 0")
    for ctrl in batch.network_controls:
        if not ctrl.control_id.strip():
            raise ArchitecturePlanError("control_id must not be blank")
        if ctrl.cloud_provider not in _SENSITIVE_CLOUDS:
            raise ArchitecturePlanError(f"unsupported cloud_provider: {ctrl.cloud_provider}")
        if ctrl.pki_rotation_days <= 0:
            raise ArchitecturePlanError("pki_rotation_days must be positive")
    for wf in batch.agent_workflows:
        if not wf.workflow_id.strip():
            raise ArchitecturePlanError("workflow_id must not be blank")
        if wf.orchestrator not in _ORCHESTRATORS:
            raise ArchitecturePlanError(f"unsupported orchestrator: {wf.orchestrator}")
        if wf.max_steps <= 0:
            raise ArchitecturePlanError("max_steps must be positive")
    for tbl in batch.data_tables:
        if not tbl.table_name.strip():
            raise ArchitecturePlanError("table_name must not be blank")
        if tbl.table_format not in _TABLE_FORMATS:
            raise ArchitecturePlanError(f"unsupported table_format: {tbl.table_format}")
        if tbl.schema_evolution_mode not in _EVOLUTION_MODES:
            raise ArchitecturePlanError(
                f"unsupported schema_evolution_mode: {tbl.schema_evolution_mode}"
            )
        if tbl.snapshot_retention_days < 0:
            raise ArchitecturePlanError("snapshot_retention_days must be >= 0")


def _audit_integrations(endpoints: tuple[IntegrationEndpoint, ...]) -> list[ArchitectureFinding]:
    findings: list[ArchitectureFinding] = []
    for ep in endpoints:
        if ep.auth_mode in {"none", "static_basic"} or ep.tls_version not in _STRONG_TLS:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"INT-SEC-{ep.endpoint_id}",
                    domain="integration",
                    severity="critical",
                    target=ep.endpoint_id,
                    rule_code="INSECURE_INTEGRATION_TRANSPORT",
                    title=f"Weak auth/TLS ({ep.auth_mode}, TLS {ep.tls_version}) on {ep.endpoint_id}",
                    remediation="Enforce OAuth 2.0 or mTLS over TLS 1.3 with short-lived token exchange.",
                    estimated_annual_hours_saved=60,
                )
            )
        if ep.protocol in {"soap_wsdl", "sftp"} and (
            ep.legacy_soap_operations > 0 or not ep.schema_validated
        ):
            findings.append(
                ArchitectureFinding(
                    finding_id=f"INT-MOD-{ep.endpoint_id}",
                    domain="integration",
                    severity="high",
                    target=ep.endpoint_id,
                    rule_code="LEGACY_INTEGRATION_CONSOLIDATION",
                    title=f"Legacy {ep.protocol} integration requires manual schema maintenance",
                    remediation="Consolidate point-to-point WSDL/SFTP feeds into schema-validated JSON REST/CDC events.",
                    estimated_annual_hours_saved=140,
                )
            )
        if ep.p95_latency_ms > ep.sla_target_ms:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"INT-SLA-{ep.endpoint_id}",
                    domain="integration",
                    severity="medium",
                    target=ep.endpoint_id,
                    rule_code="INTEGRATION_SLA_BREACH",
                    title=f"p95 latency {ep.p95_latency_ms}ms exceeds {ep.sla_target_ms}ms target",
                    remediation="Introduce asynchronous queue buffering and idempotent delta sync.",
                    estimated_annual_hours_saved=85,
                )
            )
    return findings


def _audit_networks(controls: tuple[CloudNetworkControl, ...]) -> list[ArchitectureFinding]:
    findings: list[ArchitectureFinding] = []
    for ctrl in controls:
        if "0.0.0.0/0" in ctrl.public_cidr_blocks or not ctrl.vpc_isolated:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"NET-ISO-{ctrl.control_id}",
                    domain="security_network",
                    severity="critical",
                    target=ctrl.control_id,
                    rule_code="PUBLIC_CIDR_OR_UNISOLATED_VPC",
                    title=f"Unrestricted CIDR or missing VPC isolation on {ctrl.cloud_provider}",
                    remediation="Restrict ingress behind private VPC endpoints, load balancer WAF, and least-privilege SG CIDRs.",
                    estimated_annual_hours_saved=50,
                )
            )
        if not ctrl.iam_least_privilege or ctrl.tls_min_version not in _STRONG_TLS:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"NET-IAM-{ctrl.control_id}",
                    domain="security_network",
                    severity="high",
                    target=ctrl.control_id,
                    rule_code="IAM_OR_TLS_POSTURE_GAP",
                    title="Over-privileged IAM role or deprecated TLS floor detected",
                    remediation="Apply scoped IAM policies and enforce TLS 1.2+/1.3 across all edge listeners.",
                    estimated_annual_hours_saved=45,
                )
            )
        if ctrl.pki_rotation_days > 90 or not ctrl.waf_enabled:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"NET-PKI-{ctrl.control_id}",
                    domain="security_network",
                    severity="medium",
                    target=ctrl.control_id,
                    rule_code="PKI_ROTATION_OR_WAF_GAP",
                    title="Long PKI certificate rotation window or missing WAF protection",
                    remediation="Automate <=90-day PKI certificate rotation and enable managed edge WAF rules.",
                    estimated_annual_hours_saved=30,
                )
            )
    return findings


def _audit_agents(workflows: tuple[AgentWorkflowSpec, ...]) -> list[ArchitectureFinding]:
    findings: list[ArchitectureFinding] = []
    for wf in workflows:
        unapproved = set(wf.mutating_tools) - set(wf.human_approval_nodes)
        if unapproved:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"AGT-HITL-{wf.workflow_id}",
                    domain="agent_extensibility",
                    severity="critical",
                    target=wf.workflow_id,
                    rule_code="UNGUARDED_MUTATING_AGENT_TOOL",
                    title=f"Mutating tools lack human-in-the-loop gate: {sorted(unapproved)}",
                    remediation="Insert explicit approval checkpoints ahead of mutating ERP/HCM tool calls.",
                    estimated_annual_hours_saved=120,
                )
            )
        if wf.max_steps > 25 or not wf.fallback_node or not wf.deterministic_tool_allowlist:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"AGT-BOUND-{wf.workflow_id}",
                    domain="agent_extensibility",
                    severity="high",
                    target=wf.workflow_id,
                    rule_code="UNBOUNDED_AGENT_TOPOLOGY",
                    title=f"{wf.orchestrator} workflow lacks bounded step cap, fallback node, or allowlist",
                    remediation="Cap state-graph step budget <=25, require fallback routing, and lock deterministic tool allowlists.",
                    estimated_annual_hours_saved=90,
                )
            )
        if not wf.pii_redaction_enabled:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"AGT-PII-{wf.workflow_id}",
                    domain="agent_extensibility",
                    severity="medium",
                    target=wf.workflow_id,
                    rule_code="MISSING_AGENT_PII_REDACTION",
                    title="Agent trace and prompt pipeline missing PII masking",
                    remediation="Enable pre-model PII tokenization and tenant-scoped audit redaction.",
                    estimated_annual_hours_saved=40,
                )
            )
    return findings


def _audit_data_cloud(tables: tuple[DataCloudTableSpec, ...]) -> list[ArchitectureFinding]:
    findings: list[ArchitectureFinding] = []
    for tbl in tables:
        if not tbl.row_level_security:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"DAT-RLS-{tbl.table_name}",
                    domain="data_cloud",
                    severity="critical",
                    target=tbl.table_name,
                    rule_code="MISSING_ROW_LEVEL_SECURITY",
                    title=f"Analytical table {tbl.table_name} lacks row-level security",
                    remediation="Enforce role-based row-level security policies within the unified data core.",
                    estimated_annual_hours_saved=75,
                )
            )
        if tbl.table_format != "apache_iceberg" or not tbl.partitioned_by:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"DAT-ICE-{tbl.table_name}",
                    domain="data_cloud",
                    severity="high" if tbl.table_format == "csv" else "medium",
                    target=tbl.table_name,
                    rule_code="NON_ICEBERG_OR_UNPARTITIONED_TABLE",
                    title=f"Table {tbl.table_name} uses {tbl.table_format} without open Iceberg partitioning",
                    remediation="Migrate analytical datasets to partitioned Apache Iceberg tables for zero-copy analytics.",
                    estimated_annual_hours_saved=110,
                )
            )
        if tbl.schema_evolution_mode == "uncontrolled" or tbl.snapshot_retention_days < 7:
            findings.append(
                ArchitectureFinding(
                    finding_id=f"DAT-EVO-{tbl.table_name}",
                    domain="data_cloud",
                    severity="low",
                    target=tbl.table_name,
                    rule_code="UNCONTROLLED_SCHEMA_OR_SHORT_RETENTION",
                    title="Uncontrolled schema evolution or <7-day snapshot time-travel window",
                    remediation="Adopt strict/compatible Iceberg schema evolution with >=7-day snapshot retention.",
                    estimated_annual_hours_saved=35,
                )
            )
    return findings


def evaluate_enterprise_architecture(
    batch: EnterpriseDiscoveryBatch,
) -> EnterpriseArchitectureReport:
    """Evaluate enterprise as-is systems and produce a prioritized to-be architecture blueprint."""
    _validate_batch(batch)
    findings = [
        *_audit_integrations(batch.integrations),
        *_audit_networks(batch.network_controls),
        *_audit_agents(batch.agent_workflows),
        *_audit_data_cloud(batch.data_tables),
    ]
    by_severity = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    penalty = 0
    hours_saved = 0
    for f in findings:
        by_severity[f.severity] += 1
        penalty += _SEVERITY_WEIGHTS[f.severity]
        hours_saved += f.estimated_annual_hours_saved

    score = max(0, 100 - penalty)
    if score >= 85:
        tier = "ready"
    elif score >= 60:
        tier = "transitional"
    else:
        tier = "remediation_required"

    recommendations = tuple(dict.fromkeys(f.remediation for f in findings))
    total_checked = (
        len(batch.integrations)
        + len(batch.network_controls)
        + len(batch.agent_workflows)
        + len(batch.data_tables)
    )
    return EnterpriseArchitectureReport(
        tenant_id=batch.tenant_id,
        overall_readiness_score=score,
        readiness_tier=tier,
        by_severity=by_severity,
        total_checked=total_checked,
        estimated_annual_hours_saved=hours_saved,
        findings=tuple(findings),
        to_be_recommendations=recommendations,
    )


def run_architecture_discovery_benchmark() -> dict[str, Any]:
    """Compare legacy unvalidated architecture against governed to-be target state."""
    legacy = EnterpriseDiscoveryBatch(
        tenant_id="benchmark-enterprise",
        integrations=(
            IntegrationEndpoint(
                endpoint_id="legacy-payroll-soap",
                protocol="soap_wsdl",
                auth_mode="static_basic",
                tls_version="1.1",
                p95_latency_ms=1400,
                sla_target_ms=500,
                schema_validated=False,
                legacy_soap_operations=14,
            ),
        ),
        network_controls=(
            CloudNetworkControl(
                control_id="aws-prod-edge",
                cloud_provider="aws",
                vpc_isolated=False,
                public_cidr_blocks=("0.0.0.0/0",),
                tls_min_version="1.1",
                iam_least_privilege=False,
                pki_rotation_days=180,
                waf_enabled=False,
            ),
        ),
        agent_workflows=(
            AgentWorkflowSpec(
                workflow_id="journal-approval-agent",
                orchestrator="langgraph",
                max_steps=50,
                mutating_tools=("post_journal",),
                human_approval_nodes=(),
                fallback_node=None,
                deterministic_tool_allowlist=False,
                pii_redaction_enabled=False,
            ),
        ),
        data_tables=(
            DataCloudTableSpec(
                table_name="fin_ledger_export",
                table_format="csv",
                partitioned_by=(),
                snapshot_retention_days=1,
                schema_evolution_mode="uncontrolled",
                row_level_security=False,
            ),
        ),
    )
    modern = EnterpriseDiscoveryBatch(
        tenant_id="benchmark-enterprise",
        integrations=(
            IntegrationEndpoint(
                endpoint_id="unified-payroll-cdc",
                protocol="iceberg_cdc",
                auth_mode="oauth2",
                tls_version="1.3",
                p95_latency_ms=180,
                sla_target_ms=500,
                schema_validated=True,
                legacy_soap_operations=0,
            ),
        ),
        network_controls=(
            CloudNetworkControl(
                control_id="aws-prod-edge",
                cloud_provider="aws",
                vpc_isolated=True,
                public_cidr_blocks=("10.20.0.0/16",),
                tls_min_version="1.3",
                iam_least_privilege=True,
                pki_rotation_days=30,
                waf_enabled=True,
            ),
        ),
        agent_workflows=(
            AgentWorkflowSpec(
                workflow_id="journal-approval-agent",
                orchestrator="langgraph",
                max_steps=12,
                mutating_tools=("post_journal",),
                human_approval_nodes=("post_journal",),
                fallback_node="escalate_controller",
                deterministic_tool_allowlist=True,
                pii_redaction_enabled=True,
            ),
        ),
        data_tables=(
            DataCloudTableSpec(
                table_name="fin_ledger_core",
                table_format="apache_iceberg",
                partitioned_by=("fiscal_year", "entity_code"),
                snapshot_retention_days=30,
                schema_evolution_mode="compatible",
                row_level_security=True,
            ),
        ),
    )
    legacy_report = evaluate_enterprise_architecture(legacy)
    modern_report = evaluate_enterprise_architecture(modern)
    return {
        "as_is_score": legacy_report.overall_readiness_score,
        "to_be_score": modern_report.overall_readiness_score,
        "as_is_findings": len(legacy_report.findings),
        "to_be_findings": len(modern_report.findings),
        "estimated_annual_hours_saved": legacy_report.estimated_annual_hours_saved,
    }
