"""Tests for enterprise integration, cloud security, agentic workflow, and Iceberg discovery."""

import pytest
from fastapi.testclient import TestClient

from commerceerp.api import create_app
from commerceerp.enterprise_architecture_planner import (
    AgentWorkflowSpec,
    ArchitecturePlanError,
    CloudNetworkControl,
    DataCloudTableSpec,
    EnterpriseDiscoveryBatch,
    IntegrationEndpoint,
    evaluate_enterprise_architecture,
    run_architecture_discovery_benchmark,
)


def _clean_batch() -> EnterpriseDiscoveryBatch:
    return EnterpriseDiscoveryBatch(
        tenant_id="anz-ent-01",
        integrations=(
            IntegrationEndpoint(
                endpoint_id="core-rest",
                protocol="rest_json",
                auth_mode="oauth2",
                tls_version="1.3",
                p95_latency_ms=140,
                sla_target_ms=400,
                schema_validated=True,
            ),
        ),
        network_controls=(
            CloudNetworkControl(
                control_id="gcp-vpc-01",
                cloud_provider="gcp",
                vpc_isolated=True,
                public_cidr_blocks=("10.10.0.0/16",),
                tls_min_version="1.3",
                iam_least_privilege=True,
                pki_rotation_days=30,
                waf_enabled=True,
            ),
        ),
        agent_workflows=(
            AgentWorkflowSpec(
                workflow_id="extend-agent-01",
                orchestrator="langgraph",
                max_steps=10,
                mutating_tools=("update_cost_center",),
                human_approval_nodes=("update_cost_center",),
                fallback_node="manual_review",
                deterministic_tool_allowlist=True,
                pii_redaction_enabled=True,
            ),
        ),
        data_tables=(
            DataCloudTableSpec(
                table_name="hcm_headcount_iceberg",
                table_format="apache_iceberg",
                partitioned_by=("country_code", "period"),
                snapshot_retention_days=30,
                schema_evolution_mode="compatible",
                row_level_security=True,
            ),
        ),
    )


def test_clean_enterprise_architecture_is_ready():
    report = evaluate_enterprise_architecture(_clean_batch())
    assert report.overall_readiness_score == 100
    assert report.readiness_tier == "ready"
    assert report.total_checked == 4
    assert report.findings == ()
    assert report.by_severity == {"critical": 0, "high": 0, "medium": 0, "low": 0}


def test_validation_rejects_empty_and_invalid_inputs():
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(EnterpriseDiscoveryBatch(tenant_id="  "))
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(EnterpriseDiscoveryBatch(tenant_id="t1"))
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                integrations=(IntegrationEndpoint("ep1", "ftp_raw", "oauth2"),),
            )
        )
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                integrations=(IntegrationEndpoint("ep1", "rest_json", "magic"),),
            )
        )
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                integrations=(IntegrationEndpoint("ep1", "rest_json", "oauth2", p95_latency_ms=-1),),
            )
        )
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                network_controls=(CloudNetworkControl("c1", "aws", pki_rotation_days=0),),
            )
        )
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                agent_workflows=(AgentWorkflowSpec("wf1", "unknown", 5),),
            )
        )
    with pytest.raises(ArchitecturePlanError):
        evaluate_enterprise_architecture(
            EnterpriseDiscoveryBatch(
                tenant_id="t1",
                data_tables=(DataCloudTableSpec("tbl1", "xlsx"),),
            )
        )


def test_detects_cross_domain_architecture_risks():
    batch = EnterpriseDiscoveryBatch(
        tenant_id="anz-legacy",
        integrations=(
            IntegrationEndpoint(
                endpoint_id="soap-hr",
                protocol="soap_wsdl",
                auth_mode="static_basic",
                tls_version="1.0",
                p95_latency_ms=900,
                sla_target_ms=400,
                schema_validated=False,
                legacy_soap_operations=8,
            ),
        ),
        network_controls=(
            CloudNetworkControl(
                control_id="aws-net",
                cloud_provider="aws",
                vpc_isolated=False,
                public_cidr_blocks=("0.0.0.0/0",),
                tls_min_version="1.1",
                iam_least_privilege=False,
                pki_rotation_days=120,
                waf_enabled=False,
            ),
        ),
        agent_workflows=(
            AgentWorkflowSpec(
                workflow_id="lowcode-flow",
                orchestrator="low_code",
                max_steps=40,
                mutating_tools=("approve_invoice",),
                human_approval_nodes=(),
                fallback_node=None,
                deterministic_tool_allowlist=False,
                pii_redaction_enabled=False,
            ),
        ),
        data_tables=(
            DataCloudTableSpec(
                table_name="raw_payroll_csv",
                table_format="csv",
                partitioned_by=(),
                snapshot_retention_days=3,
                schema_evolution_mode="uncontrolled",
                row_level_security=False,
            ),
        ),
    )
    report = evaluate_enterprise_architecture(batch)
    codes = {f.rule_code for f in report.findings}
    assert {
        "INSECURE_INTEGRATION_TRANSPORT",
        "LEGACY_INTEGRATION_CONSOLIDATION",
        "INTEGRATION_SLA_BREACH",
        "PUBLIC_CIDR_OR_UNISOLATED_VPC",
        "IAM_OR_TLS_POSTURE_GAP",
        "PKI_ROTATION_OR_WAF_GAP",
        "UNGUARDED_MUTATING_AGENT_TOOL",
        "UNBOUNDED_AGENT_TOPOLOGY",
        "MISSING_AGENT_PII_REDACTION",
        "MISSING_ROW_LEVEL_SECURITY",
        "NON_ICEBERG_OR_UNPARTITIONED_TABLE",
        "UNCONTROLLED_SCHEMA_OR_SHORT_RETENTION",
    } <= codes
    assert report.readiness_tier == "remediation_required"
    assert report.overall_readiness_score == 0
    assert report.estimated_annual_hours_saved > 500


def test_benchmark_and_api_endpoint():
    bench = run_architecture_discovery_benchmark()
    assert bench["as_is_score"] == 0
    assert bench["to_be_score"] == 100
    assert bench["to_be_findings"] == 0
    assert bench["as_is_findings"] == 12

    client = TestClient(create_app())
    ok = client.post(
        "/api/v1/architecture/discover",
        json={
            "tenant_id": "anz-api-01",
            "integrations": [
                {
                    "endpoint_id": "sftp-payroll",
                    "protocol": "sftp",
                    "auth_mode": "static_basic",
                    "schema_validated": False,
                }
            ],
            "data_tables": [
                {
                    "table_name": "gl_summary",
                    "table_format": "apache_iceberg",
                    "partitioned_by": ["period"],
                    "row_level_security": True,
                }
            ],
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["tenant_id"] == "anz-api-01"
    assert body["by_severity"]["critical"] == 1
    assert body["by_severity"]["high"] == 1

    bad = client.post("/api/v1/architecture/discover", json={"tenant_id": ""})
    assert bad.status_code == 422
