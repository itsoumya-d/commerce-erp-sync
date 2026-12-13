import pytest

from commerceerp.master_data import (
    HierarchyNode,
    MasterDataGovernanceEngine,
    MasterDataGovernanceError,
    MasterProductRecord,
    benchmark_master_data_governance,
    valid_ean13,
)


def _seeded_engine() -> MasterDataGovernanceEngine:
    eng = MasterDataGovernanceEngine()
    eng.grant_user_access("admin1", "admin", approved_by="mgr1")
    eng.grant_user_access("steward1", "steward", approved_by="admin1", actor_id="admin1")
    eng.grant_user_access("viewer1", "viewer", approved_by="admin1", actor_id="admin1")
    eng.add_hierarchy_node(HierarchyNode("DIV_LIVING", "Living", "division"), actor_id="admin1")
    eng.add_hierarchy_node(HierarchyNode("CAT_APPLIANCE", "Appliances", "category", parent_id="DIV_LIVING"), actor_id="admin1")
    return eng


def test_ean13_and_master_record_upsert_normal_flow() -> None:
    assert valid_ean13("9400550000108")
    assert not valid_ean13("9400550000100")
    eng = _seeded_engine()
    rec = MasterProductRecord("SKU-100", "Toaster", "9400550000108", "CAT_APPLIANCE", "SUP-9", 1500, 2900)
    saved = eng.upsert_master_record(rec, actor_id="steward1")
    assert saved.sku == "SKU-100"
    assert eng.audit_compliance() == {
        "total_records": 1,
        "compliant_records": 1,
        "compliance_rate": 1.0,
        "findings": [],
    }


def test_duplicate_barcode_and_barcode_rotation() -> None:
    eng = _seeded_engine()
    eng.upsert_master_record(MasterProductRecord("SKU-1", "Item A", "9400550000108", "CAT_APPLIANCE", "SUP-1", 500, 999), "steward1")
    with pytest.raises(MasterDataGovernanceError) as exc:
        eng.upsert_master_record(MasterProductRecord("SKU-2", "Item B", "9400550000108", "CAT_APPLIANCE", "SUP-1", 500, 999), "steward1")
    assert exc.value.code == "DUPLICATE_BARCODE"

    # Re-assign SKU-1 to a new valid EAN-13 frees old EAN-13
    eng.upsert_master_record(MasterProductRecord("SKU-1", "Item A", "9400550000115", "CAT_APPLIANCE", "SUP-1", 500, 999), "steward1")
    reused = eng.upsert_master_record(MasterProductRecord("SKU-2", "Item B", "9400550000108", "CAT_APPLIANCE", "SUP-1", 500, 999), "steward1")
    assert reused.sku == "SKU-2"


def test_hierarchy_orphan_and_cycle_prevention() -> None:
    eng = _seeded_engine()
    with pytest.raises(MasterDataGovernanceError) as exc:
        eng.add_hierarchy_node(HierarchyNode("CAT_BAD", "Orphan", "category", parent_id="NO_SUCH_DIV"), "admin1")
    assert exc.value.code == "ORPHAN_HIERARCHY_PARENT"

    with pytest.raises(MasterDataGovernanceError) as exc2:
        eng.add_hierarchy_node(HierarchyNode("DIV_LIVING", "SelfLoop", "division", parent_id="DIV_LIVING"), "admin1")
    assert exc2.value.code == "CYCLE_IN_HIERARCHY"


def test_rbac_access_control_and_revocation() -> None:
    eng = _seeded_engine()
    with pytest.raises(MasterDataGovernanceError) as exc:
        eng.upsert_master_record(MasterProductRecord("SKU-9", "Test", "9400550000109", "CAT_APPLIANCE", "SUP-1", 100, 200), "viewer1")
    assert exc.value.code == "ACCESS_DENIED"

    eng.revoke_user_access("steward1", actor_id="admin1")
    with pytest.raises(MasterDataGovernanceError):
        eng.authorize_change("steward1", "upsert_record")


def test_compliance_audit_detects_negative_margin_and_deactivated_category() -> None:
    eng = _seeded_engine()
    eng.upsert_master_record(MasterProductRecord("SKU-MARGIN", "LossLeader", "9400550000108", "CAT_APPLIANCE", "SUP-1", 5000, 3500), "steward1")
    eng.nodes["CAT_APPLIANCE"].active = False
    report = eng.audit_compliance()
    assert report["total_records"] == 1
    assert report["compliant_records"] == 0
    assert report["compliance_rate"] == 0.0
    issues = {f["issue"] for f in report["findings"]}  # type: ignore[index]
    assert issues == {"INACTIVE_OR_MISSING_CATEGORY", "NEGATIVE_RETAIL_MARGIN"}


def test_master_data_governance_benchmark_catches_all() -> None:
    res = benchmark_master_data_governance()
    assert res == {"total": 10, "baseline_caught": 0, "governed_caught": 10}
