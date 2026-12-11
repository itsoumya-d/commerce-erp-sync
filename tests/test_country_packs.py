from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from commerceerp.country_packs import (
    calculate_vat_minor_units,
    is_small_invoice,
    is_within_withdrawal_window,
    load_country_pack,
    verify_minor_unit_ledger_invariant,
)
from commerceerp.shopify_migration import MultiCurrencyConfig


def test_nz_default_preserves_existing_currency_behavior() -> None:
    """Source: https://www.legislation.govt.nz/act/public/1985/0141/latest/DLM82299.html"""
    pack = load_country_pack()
    assert pack.country == "nz"
    assert pack.currency == "NZD"
    cfg = MultiCurrencyConfig.for_country("nz")
    assert cfg.base_currency == "NZD"
    assert cfg.get_price("SKU-1", Decimal("39.95"), "CAD") == Decimal("32.76")
    assert calculate_vat_minor_units(10000, country="nz") == (1500, 11500)


def test_de_official_worked_examples() -> None:
    """Sources:
    - VAT 19% / 7% (UStG § 12): https://www.gesetze-im-internet.de/ustg_1980/__12.html
    - Withdrawal 14 days (BGB § 355): https://www.gesetze-im-internet.de/bgb/__355.html
    - Small invoice <= 250 EUR (UStDV § 33): https://www.gesetze-im-internet.de/ustdv_1980/__33.html
    """
    pack = load_country_pack("de")
    assert pack.currency == "EUR"
    assert pack.country == "de"

    # Worked VAT examples in minor units (EUR cents)
    assert calculate_vat_minor_units(10000, country="de", reduced=False) == (1900, 11900)
    assert calculate_vat_minor_units(10000, country="de", reduced=True) == (700, 10700)

    # Worked consumer withdrawal window (BGB § 355(2): 14 days)
    assert is_within_withdrawal_window(10, country="de") is True

    # Worked Kleinbetragsrechnung check (UStDV § 33: <= 250 EUR = 25000 cents)
    assert is_small_invoice(11900, country="de") is True

    de_cfg = MultiCurrencyConfig.for_country("de")
    assert de_cfg.base_currency == "EUR"


def test_empty_malformed_and_unknown_country_error() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        load_country_pack("")
    with pytest.raises(ValueError, match="unsupported country"):
        load_country_pack("xx")
    with pytest.raises(ValueError, match="non-negative integer"):
        calculate_vat_minor_units(-50, country="de")
    with pytest.raises(ValueError, match="non-negative integer"):
        calculate_vat_minor_units(10.5, country="de")  # type: ignore[arg-type]


def test_boundaries_de_withdrawal_and_small_invoice() -> None:
    assert is_within_withdrawal_window(0, country="de") is True
    assert is_within_withdrawal_window(14, country="de") is True
    assert is_within_withdrawal_window(15, country="de") is False

    assert is_small_invoice(25000, country="de") is True
    assert is_small_invoice(25001, country="de") is False


def test_missing_packs_dir_dependency_failure(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="pack not found"):
        load_country_pack("de", packs_dir=tmp_path / "missing-packs")


def test_invariant_minor_unit_zero_sum_and_idempotent_lookup() -> None:
    res = verify_minor_unit_ledger_invariant(seed=42, ops=100, country="de")
    assert res["ops"] == 100
    assert res["ledger_residual_minor"] == 0
    assert load_country_pack("de") == load_country_pack("de")
