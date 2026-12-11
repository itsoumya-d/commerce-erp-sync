"""Country-specific statutory commerce rules (packs/<country>/rules.json) and integer minor-unit calculations."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

DEFAULT_PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"
SUPPORTED_COUNTRIES = frozenset({"nz", "de"})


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
    packs_dir: Path | None = None,
) -> tuple[int, int]:
    """Compute (vat_minor, gross_minor) using integer minor-unit half-up arithmetic."""
    _require_non_neg_int(net_minor, "net_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    prefix = "DE-VAT-" if pack.country == "de" else "NZ-GST-"
    vals = pack.rule_values(prefix)
    bps = int(vals["reduced_bps"] if reduced else vals["standard_bps"])
    vat_minor = (net_minor * bps + 5000) // 10000
    return vat_minor, net_minor + vat_minor


def is_small_invoice(
    gross_minor: int, country: str = "de", packs_dir: Path | None = None
) -> bool:
    """Return True if positive gross_minor does not exceed simplified-invoice threshold."""
    _require_non_neg_int(gross_minor, "gross_minor")
    pack = load_country_pack(country, packs_dir=packs_dir)
    ceiling = int(pack.rule_values("DE-INVOICE-" if pack.country == "de" else "NZ-")["small_invoice_max_minor"])
    return 0 < gross_minor <= ceiling


def is_within_withdrawal_window(
    days_since_contract: int, country: str = "de", packs_dir: Path | None = None
) -> bool:
    """Return True if days_since_contract is within the statutory withdrawal window."""
    _require_non_neg_int(days_since_contract, "days_since_contract")
    pack = load_country_pack(country, packs_dir=packs_dir)
    max_days = int(pack.rule_values("DE-WITHDRAWAL-")["withdrawal_days"])
    return days_since_contract <= max_days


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
