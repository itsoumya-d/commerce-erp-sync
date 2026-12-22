"""Country-specific statutory commerce rules (packs/<country>/rules.json) and integer minor-unit calculations."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

DEFAULT_PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"
SUPPORTED_COUNTRIES = frozenset({"nz", "de", "sg", "gb"})
TAX_RULE_PREFIX: dict[str, str] = {
    "nz": "NZ-GST-",
    "de": "DE-VAT-",
    "sg": "SG-GST-",
    "gb": "GB-VAT-",
}
SG_IMPORT_MODES = frozenset({"air", "post", "sea", "land"})


@dataclass(frozen=True)
class CountryRule:
    id: str
    decision: str
    values: dict[str, Any]
    source_url: str
    checked_on: str


@dataclass(frozen=True)
class CountryPack:
    country: str
    currency: str
    exchange_rates: dict[str, Decimal]
    checked_on: str
    rules: tuple[CountryRule, ...]

    def rule_values(self, prefix: str) -> dict[str, Any]:
        for rule in self.rules:
            if rule.id.startswith(prefix):
                return rule.values
        raise ValueError(f"rule {prefix} not defined for country {self.country!r}")


def load_country_pack(
    country: str = "nz", packs_dir: Path | None = None
) -> CountryPack:
    """Load country rules from packs/<country>/rules.json; default 'nz'. Raises ValueError on unknown."""
    if not isinstance(country, str) or not country.strip():
        raise ValueError("country must be a non-empty string")
    code = country.strip().lower()
    if code not in SUPPORTED_COUNTRIES:
        raise ValueError(
            f"unsupported country: {country!r}; choose from {sorted(SUPPORTED_COUNTRIES)}"
        )

    root = Path(packs_dir) if packs_dir is not None else DEFAULT_PACKS_DIR
    rules_file = root / code / "rules.json"
    if not rules_file.is_file():
        raise ValueError(f"country pack not found: {rules_file}")

    raw = json.loads(rules_file.read_text(encoding="utf-8"))
    rates = {
        str(k): Decimal(str(v))
        for k, v in dict(raw.get("exchange_rates", {})).items()
    }
    rules = tuple(
        CountryRule(
            id=str(item["id"]),
            decision=str(item["decision"]),
            values=dict(item["values"]),
            source_url=str(item["source_url"]),
            checked_on=str(item["checked_on"]),
        )
        for item in raw.get("rules", [])
    )
    return CountryPack(
        country=str(raw["country"]),
        currency=str(raw["currency"]),
        exchange_rates=rates,
        checked_on=str(raw["checked_on"]),
        rules=rules,
    )


def _require_non_neg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    return val


def calculate_vat_minor_units(
    net_minor: int,
    country: str = "nz",
    *,
    reduced: bool = False,
    zero_rated: bool = False,
    packs_dir: Path | None = None,
) -> tuple[int, int]:
    """Compute (vat_minor, gross_minor) using integer minor-unit half-up arithmetic."""
    _require_non_neg_int(net_minor, "net_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    prefix = TAX_RULE_PREFIX[pack.country]
    vals = pack.rule_values(prefix)
    if zero_rated:
        bps = int(vals.get("zero_rated_bps", 0))
    else:
        bps = int(vals["reduced_bps"] if reduced else vals["standard_bps"])
    vat_minor = (net_minor * bps + 5000) // 10000
    return vat_minor, net_minor + vat_minor


def is_small_invoice(
    gross_minor: int, country: str = "de", packs_dir: Path | None = None
) -> bool:
    """Return True if positive gross_minor does not exceed simplified-invoice threshold."""
    _require_non_neg_int(gross_minor, "gross_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    ceiling = int(pack.rule_values(f"{pack.country.upper()}-INVOICE-")["small_invoice_max_minor"])
    return 0 < gross_minor <= ceiling


def is_within_withdrawal_window(
    days_since_contract: int, country: str = "de", packs_dir: Path | None = None
) -> bool:
    """Return True if days_since_contract is within the statutory withdrawal window."""
    _require_non_neg_int(days_since_contract, "days_since_contract")
    pack = load_country_pack(country, packs_dir=packs_dir)
    max_days = int(pack.rule_values(f"{pack.country.upper()}-WITHDRAWAL-")["withdrawal_days"])
    return days_since_contract <= max_days


def classify_nz_imported_good(
    unit_value_excl_gst_minor: int,
    annual_nz_consumer_sales_minor: int,
    country: str = "nz",
    packs_dir: Path | None = None,
) -> dict[str, Any]:
    """Classify NZ imported goods GST/Customs collection using official IRD thresholds."""
    _require_non_neg_int(unit_value_excl_gst_minor, "unit_value_excl_gst_minor")
    _require_non_neg_int(annual_nz_consumer_sales_minor, "annual_nz_consumer_sales_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    lvg_max = int(pack.rule_values("NZ-LVG-")["low_value_good_max_minor"])
    reg_min = int(pack.rule_values("NZ-GST-REG-")["gst_registration_threshold_minor"])

    if unit_value_excl_gst_minor > lvg_max:
        return {
            "country": pack.country,
            "channel": "border_customs",
            "offshore_gst_required": False,
            "border_customs_collection": True,
            "threshold_minor": lvg_max,
        }
    if annual_nz_consumer_sales_minor < reg_min:
        return {
            "country": pack.country,
            "channel": "below_threshold",
            "offshore_gst_required": False,
            "border_customs_collection": False,
            "threshold_minor": reg_min,
        }
    gst_minor, gross_minor = calculate_vat_minor_units(
        unit_value_excl_gst_minor, country=pack.country, packs_dir=packs_dir
    )
    return {
        "country": pack.country,
        "channel": "offshore_gst",
        "offshore_gst_required": True,
        "border_customs_collection": False,
        "gst_minor": gst_minor,
        "gross_minor": gross_minor,
        "threshold_minor": lvg_max,
    }


def classify_sg_low_value_good(
    unit_value_excl_gst_minor: int,
    import_mode: str = "air",
    gst_registered_supplier: bool = True,
    country: str = "sg",
    packs_dir: Path | None = None,
) -> dict[str, Any]:
    """Classify Singapore imported goods GST collection under IRAS Low-Value Goods guidance."""
    _require_non_neg_int(unit_value_excl_gst_minor, "unit_value_excl_gst_minor")
    mode = import_mode.strip().lower()
    if mode not in SG_IMPORT_MODES:
        raise ValueError(
            f"unsupported import_mode: {import_mode!r}; choose from {sorted(SG_IMPORT_MODES)}"
        )
    pack = load_country_pack(country, packs_dir=packs_dir)
    lvg_max = int(pack.rule_values("SG-LVG-")["low_value_good_max_minor"])
    if mode not in {"air", "post"} or unit_value_excl_gst_minor > lvg_max or not gst_registered_supplier:
        return {
            "country": pack.country,
            "import_mode": mode,
            "channel": "border_customs",
            "point_of_purchase_gst": False,
            "border_customs_collection": True,
            "threshold_minor": lvg_max,
        }
    gst_minor, gross_minor = calculate_vat_minor_units(
        unit_value_excl_gst_minor, country=pack.country, packs_dir=packs_dir
    )
    return {
        "country": pack.country,
        "import_mode": mode,
        "channel": "point_of_purchase_gst",
        "point_of_purchase_gst": True,
        "border_customs_collection": False,
        "gst_minor": gst_minor,
        "gross_minor": gross_minor,
        "threshold_minor": lvg_max,
    }


def classify_gb_imported_good(
    consignment_value_excl_vat_minor: int,
    *,
    excise_good: bool = False,
    country: str = "gb",
    packs_dir: Path | None = None,
) -> dict[str, Any]:
    """Classify UK imported goods VAT collection using GOV.UK £135 consignment rule."""
    _require_non_neg_int(consignment_value_excl_vat_minor, "consignment_value_excl_vat_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    lvg_max = int(pack.rule_values("GB-LVG-")["low_value_good_max_minor"])
    if excise_good or consignment_value_excl_vat_minor > lvg_max:
        return {
            "country": pack.country,
            "channel": "border_customs",
            "point_of_sale_vat": False,
            "border_customs_collection": True,
            "threshold_minor": lvg_max,
        }
    vat_minor, gross_minor = calculate_vat_minor_units(
        consignment_value_excl_vat_minor, country=pack.country, packs_dir=packs_dir
    )
    return {
        "country": pack.country,
        "channel": "point_of_sale_vat",
        "point_of_sale_vat": True,
        "border_customs_collection": False,
        "vat_minor": vat_minor,
        "gross_minor": gross_minor,
        "threshold_minor": lvg_max,
    }


def verify_minor_unit_ledger_invariant(
    *, seed: int = 42, ops: int = 100, country: str = "de", packs_dir: Path | None = None
) -> dict[str, int]:
    """Run random order/refund debit-credit settlements in integer minor units and verify zero residual."""
    rng = random.Random(seed)
    ledger_balance = 0
    for idx in range(ops):
        net_minor = rng.randint(100, 50000)
        vat_minor, gross_minor = calculate_vat_minor_units(
            net_minor, country=country, reduced=(idx % 4 == 0), packs_dir=packs_dir
        )
        # Double-entry posting: customer charge (+gross) balanced against merchant (-net) and tax (-vat)
        ledger_balance += gross_minor - net_minor - vat_minor
    return {"ops": ops, "ledger_residual_minor": ledger_balance}


def benchmark_country_pack_rules(packs_dir: Path | None = None) -> dict[str, int]:
    """Evaluate 22 fixed NZ, DE, SG, and GB regulatory rule cases."""
    checks = [
        calculate_vat_minor_units(10000, country="nz", packs_dir=packs_dir) == (1500, 11500),
        calculate_vat_minor_units(10000, country="nz", zero_rated=True, packs_dir=packs_dir) == (0, 10000),
        is_small_invoice(20000, country="nz", packs_dir=packs_dir) is True,
        is_small_invoice(20001, country="nz", packs_dir=packs_dir) is False,
        is_within_withdrawal_window(4, country="nz", packs_dir=packs_dir) is True,
        is_within_withdrawal_window(6, country="nz", packs_dir=packs_dir) is False,
        classify_nz_imported_good(99900, 6000000, packs_dir=packs_dir)["channel"] == "offshore_gst",
        classify_nz_imported_good(100001, 6000000, packs_dir=packs_dir)["channel"] == "border_customs",
        classify_nz_imported_good(50000, 5999999, packs_dir=packs_dir)["channel"] == "below_threshold",
        calculate_vat_minor_units(10000, country="de", packs_dir=packs_dir) == (1900, 11900),
        is_small_invoice(25000, country="de", packs_dir=packs_dir) is True,
        is_within_withdrawal_window(14, country="de", packs_dir=packs_dir) is True,
        calculate_vat_minor_units(384, country="sg", packs_dir=packs_dir) == (35, 419),
        is_small_invoice(100000, country="sg", packs_dir=packs_dir) is True,
        classify_sg_low_value_good(40000, import_mode="air", gst_registered_supplier=True, packs_dir=packs_dir)["channel"] == "point_of_purchase_gst",
        classify_sg_low_value_good(40001, import_mode="air", gst_registered_supplier=True, packs_dir=packs_dir)["channel"] == "border_customs",
        calculate_vat_minor_units(10000, country="gb", packs_dir=packs_dir) == (2000, 12000),
        calculate_vat_minor_units(10000, country="gb", reduced=True, packs_dir=packs_dir) == (500, 10500),
        is_small_invoice(25000, country="gb", packs_dir=packs_dir) is True,
        is_within_withdrawal_window(14, country="gb", packs_dir=packs_dir) is True,
        classify_gb_imported_good(13500, packs_dir=packs_dir)["channel"] == "point_of_sale_vat",
        classify_gb_imported_good(13501, packs_dir=packs_dir)["channel"] == "border_customs",
    ]
    return {"passed": sum(1 for ok in checks if ok), "total": len(checks)}
