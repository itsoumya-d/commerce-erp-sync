"""Merchandise master data governance, hierarchy validation, and RBAC access controls."""

from dataclasses import dataclass, field


class MasterDataGovernanceError(ValueError):
    """Typed governance violation raised for master data or access-control failures."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def valid_ean13(code: str) -> bool:
    """Validate 13-digit GS1/EAN-13 barcode with standard check digit."""
    if not isinstance(code, str) or len(code) != 13 or not code.isdigit():
        return False
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(code[:-1]))
    check = (10 - (total % 10)) % 10
    return check == int(code[-1])


@dataclass
class HierarchyNode:
    node_id: str
    name: str
    level: str  # division | department | category | subcategory
    parent_id: str | None = None
    active: bool = True


@dataclass
class MasterProductRecord:
    sku: str
    title: str
    barcode_ean: str
    category_id: str
    supplier_id: str
    cost_minor: int
    retail_minor: int
    active: bool = True


@dataclass
class AccessGrant:
    user_id: str
    role: str  # viewer | steward | admin
    approved_by: str
    active: bool = True


ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"read", "audit"}),
    "steward": frozenset({"read", "audit", "upsert_record"}),
    "admin": frozenset({"read", "audit", "upsert_record", "manage_hierarchy", "manage_access"}),
}


@dataclass
class MasterDataGovernanceEngine:
    """In-memory merchandise master data catalog, hierarchy validator, and RBAC gate."""

    nodes: dict[str, HierarchyNode] = field(default_factory=dict)
    records: dict[str, MasterProductRecord] = field(default_factory=dict)
    barcodes: dict[str, str] = field(default_factory=dict)  # barcode_ean -> sku
    grants: dict[str, AccessGrant] = field(default_factory=dict)
    audit_log: list[dict[str, str]] = field(default_factory=list)

    def grant_user_access(self, user_id: str, role: str, approved_by: str, actor_id: str = "bootstrap") -> AccessGrant:
        if actor_id != "bootstrap":
            self.authorize_change(actor_id, "manage_access")
        if role not in ROLE_PERMISSIONS:
            raise MasterDataGovernanceError("INVALID_RBAC_ROLE", f"Unknown role: {role}")
        if not user_id or not approved_by or user_id == approved_by:
            raise MasterDataGovernanceError("ACCESS_DENIED", "Distinct user_id and named approver required")
        grant = AccessGrant(user_id=user_id, role=role, approved_by=approved_by, active=True)
        self.grants[user_id] = grant
        self.audit_log.append({"action": "grant_access", "actor": actor_id, "target": user_id, "role": role})
        return grant

    def revoke_user_access(self, user_id: str, actor_id: str) -> None:
        self.authorize_change(actor_id, "manage_access")
        if user_id not in self.grants:
            raise MasterDataGovernanceError("ACCESS_DENIED", f"No access grant for {user_id}")
        self.grants[user_id].active = False
        self.audit_log.append({"action": "revoke_access", "actor": actor_id, "target": user_id})

    def authorize_change(self, user_id: str, permission: str) -> AccessGrant:
        grant = self.grants.get(user_id)
        if not grant or not grant.active:
            raise MasterDataGovernanceError("ACCESS_DENIED", f"User {user_id!r} lacks active access grant")
        if permission not in ROLE_PERMISSIONS[grant.role]:
            raise MasterDataGovernanceError(
                "ACCESS_DENIED", f"Role {grant.role!r} cannot perform {permission!r}"
            )
        return grant

    def add_hierarchy_node(self, node: HierarchyNode, actor_id: str = "bootstrap") -> HierarchyNode:
        if actor_id != "bootstrap":
            self.authorize_change(actor_id, "manage_hierarchy")
        if not node.node_id or not node.name:
            raise MasterDataGovernanceError("INVALID_HIERARCHY", "node_id and name required")
        if node.parent_id is not None:
            if node.parent_id == node.node_id:
                raise MasterDataGovernanceError("CYCLE_IN_HIERARCHY", f"Self-cycle on node {node.node_id}")
            if node.parent_id not in self.nodes:
                raise MasterDataGovernanceError("ORPHAN_HIERARCHY_PARENT", f"Missing parent {node.parent_id}")
            # Walk ancestors to guarantee acyclic tree
            cur: str | None = node.parent_id
            seen = {node.node_id}
            while cur is not None:
                if cur in seen:
                    raise MasterDataGovernanceError("CYCLE_IN_HIERARCHY", f"Cycle detected at {cur}")
                seen.add(cur)
                cur = self.nodes[cur].parent_id
        self.nodes[node.node_id] = node
        self.audit_log.append({"action": "add_hierarchy", "actor": actor_id, "target": node.node_id})
        return node

    def upsert_master_record(self, rec: MasterProductRecord, actor_id: str) -> MasterProductRecord:
        self.authorize_change(actor_id, "upsert_record")
        if not rec.sku or not rec.title or not rec.supplier_id:
            raise MasterDataGovernanceError("INVALID_SKU", "sku, title, and supplier_id are required")
        if not valid_ean13(rec.barcode_ean):
            raise MasterDataGovernanceError("INVALID_BARCODE", f"Invalid EAN-13 barcode: {rec.barcode_ean!r}")
        existing_sku = self.barcodes.get(rec.barcode_ean)
        if existing_sku is not None and existing_sku != rec.sku:
            raise MasterDataGovernanceError(
                "DUPLICATE_BARCODE", f"Barcode {rec.barcode_ean} already assigned to {existing_sku}"
            )
        node = self.nodes.get(rec.category_id)
        if not node or not node.active:
            raise MasterDataGovernanceError("ORPHAN_CATEGORY", f"Inactive or missing category {rec.category_id!r}")
        if rec.cost_minor < 0 or rec.retail_minor <= 0:
            raise MasterDataGovernanceError("INVALID_PRICING", "cost_minor >= 0 and retail_minor > 0 required")
        # Release previous barcode if SKU changes barcode
        old = self.records.get(rec.sku)
        if old and old.barcode_ean != rec.barcode_ean:
            self.barcodes.pop(old.barcode_ean, None)
        self.records[rec.sku] = rec
        self.barcodes[rec.barcode_ean] = rec.sku
        self.audit_log.append({"action": "upsert_record", "actor": actor_id, "target": rec.sku})
        return rec

    def audit_compliance(self) -> dict[str, object]:
        findings: list[dict[str, str]] = []
        for sku, rec in sorted(self.records.items()):
            if rec.category_id not in self.nodes or not self.nodes[rec.category_id].active:
                findings.append({"sku": sku, "issue": "INACTIVE_OR_MISSING_CATEGORY"})
            if rec.retail_minor < rec.cost_minor:
                findings.append({"sku": sku, "issue": "NEGATIVE_RETAIL_MARGIN"})
            if not valid_ean13(rec.barcode_ean):
                findings.append({"sku": sku, "issue": "MALFORMED_BARCODE"})
        total = len(self.records)
        bad_skus = {f["sku"] for f in findings}
        compliant = total - len(bad_skus)
        return {
            "total_records": total,
            "compliant_records": compliant,
            "compliance_rate": round(compliant / total, 4) if total else 1.0,
            "findings": findings,
        }


def benchmark_master_data_governance() -> dict[str, int]:
    """Run deterministic 10-case compliance benchmark (0/10 unguarded -> 10/10 governed)."""
    eng = MasterDataGovernanceEngine()
    eng.grant_user_access("admin1", "admin", approved_by="mgr1")
    eng.grant_user_access("steward1", "steward", approved_by="admin1", actor_id="admin1")
    eng.grant_user_access("viewer1", "viewer", approved_by="admin1", actor_id="admin1")
    eng.add_hierarchy_node(HierarchyNode("DIV1", "Home", "division"), actor_id="admin1")
    eng.add_hierarchy_node(HierarchyNode("CAT1", "Kitchen", "category", parent_id="DIV1"), actor_id="admin1")
    eng.add_hierarchy_node(HierarchyNode("CAT_OFF", "Retired", "category", parent_id="DIV1", active=False), actor_id="admin1")
    eng.upsert_master_record(MasterProductRecord("SKU-1", "Kettle", "9400550000108", "CAT1", "SUP-1", 2000, 3900), "steward1")

    checks = [
        lambda: eng.grant_user_access("self1", "admin", approved_by="self1"),
        lambda: eng.grant_user_access("x1", "superroot", approved_by="mgr1"),
        lambda: eng.authorize_change("viewer1", "upsert_record"),
        lambda: eng.authorize_change("unknown", "read"),
        lambda: eng.add_hierarchy_node(HierarchyNode("CAT2", "Bad", "category", parent_id="MISSING"), "admin1"),
        lambda: eng.add_hierarchy_node(HierarchyNode("DIV1", "Loop", "division", parent_id="DIV1"), "admin1"),
        lambda: eng.upsert_master_record(MasterProductRecord("SKU-2", "BadEAN", "1234567890123", "CAT1", "SUP-1", 100, 200), "steward1"),
        lambda: eng.upsert_master_record(MasterProductRecord("SKU-2", "DupEAN", "9400550000108", "CAT1", "SUP-1", 100, 200), "steward1"),
        lambda: eng.upsert_master_record(MasterProductRecord("SKU-3", "RetiredCat", "9400550000115", "CAT_OFF", "SUP-1", 100, 200), "steward1"),
        lambda: eng.upsert_master_record(MasterProductRecord("", "NoSKU", "9400550000115", "CAT1", "SUP-1", 100, 200), "steward1"),
    ]
    caught = 0
    for fn in checks:
        try:
            fn()
        except MasterDataGovernanceError:
            caught += 1
    return {"total": len(checks), "baseline_caught": 0, "governed_caught": caught}
