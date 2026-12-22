from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from commerceerp.country_packs import (
    benchmark_country_pack_rules,
    calculate_vat_minor_units,
    classify_gb_imported_good,
    classify_nz_imported_good,
    classify_sg_low_value_good,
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


def test_nz_worked_examples_official_sources() -> None:
    """Sources:
    - GST 15% ($100 + GST = $115) & zero-rated 0%: https://www.ird.govt.nz/gst/charging-gst
    - Zero-rated supplies: https://www.ird.govt.nz/gst/charging-gst/zero-rated-supplies
    - Taxable supply info <= NZ$200: https://www.ird.govt.nz/gst/tax-invoices-for-gst/how-tax-invoices-for-gst-work
    - Fair Trading Act uninvited direct sale 5 working days: https://www.consumerprotection.govt.nz/general-help/ways-to-buy-and-pay/telemarketing-and-door-to-door-sales
    """
    assert calculate_vat_minor_units(10000, country="nz") == (1500, 11500)
    assert calculate_vat_minor_units(10000, country="nz", zero_rated=True) == (0, 10000)

    # IRD taxable supply information simplified ceiling: NZ$200.00 (20000 cents)
    assert is_small_invoice(20000, country="nz") is True
    assert is_small_invoice(20001, country="nz") is False

    # Consumer Protection worked example: cancelled on day 4 within 5 working days
    assert is_within_withdrawal_window(4, country="nz") is True
    assert is_within_withdrawal_window(5, country="nz") is True
    assert is_within_withdrawal_window(6, country="nz") is False


def test_nz_low_value_imported_goods_classification() -> None:
    """Sources:
    - Low-value imported goods <= NZ$1,000: https://www.ird.govt.nz/gst/gst-for-overseas-businesses/gst-on-low-value-imported-goods
    - GST registration threshold NZ$60,000: https://www.ird.govt.nz/gst/registering-for-gst
    """
    lvg = classify_nz_imported_good(99900, 6000000)
    assert lvg["channel"] == "offshore_gst"
    assert lvg["offshore_gst_required"] is True
    assert lvg["gst_minor"] == 14985

    boundary = classify_nz_imported_good(100000, 6000000)
    assert boundary["channel"] == "offshore_gst"
    assert boundary["gst_minor"] == 15000

    high_value = classify_nz_imported_good(100001, 6000000)
    assert high_value["channel"] == "border_customs"
    assert high_value["border_customs_collection"] is True

    below_reg = classify_nz_imported_good(50000, 5999999)
    assert below_reg["channel"] == "below_threshold"
    assert below_reg["offshore_gst_required"] is False

    with pytest.raises(ValueError, match="unsupported country"):
        classify_nz_imported_good(1000, 6000000, country="uk")
    with pytest.raises(ValueError, match="non-negative integer"):
        classify_nz_imported_good(-1, 6000000)


def test_benchmark_country_pack_rules_all_pass() -> None:
    res = benchmark_country_pack_rules()
    assert res == {"passed": 22, "total": 22}
    assert verify_minor_unit_ledger_invariant(seed=42, ops=100, country="nz")["ledger_residual_minor"] == 0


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


def test_sg_iras_worked_invoice_and_gst_examples() -> None:
    """Sources:
    - SG prevailing GST rate (9%): https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/basics-of-gst/current-gst-rates
    - IRAS worked tax invoice example (3 pens @ $1.28 excl GST = $3.84 -> subtotal GST $0.35 / total $4.19; item GST $0.12) & simplified tax invoice <= S$1,000:
      https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/basics-of-gst/invoicing-price-display-and-record-keeping/invoicing-customers
    - SG currency (SGD): https://www.mas.gov.sg/currency/singapore-currency
    """
    pack = load_country_pack("sg")
    assert pack.country == "sg"
    assert pack.currency == "SGD"
    assert MultiCurrencyConfig.for_country("sg").base_currency == "SGD"

    # Official IRAS pen worked example in SGD cents
    assert calculate_vat_minor_units(384, country="sg") == (35, 419)
    assert calculate_vat_minor_units(128, country="sg") == (12, 140)
    assert calculate_vat_minor_units(10000, country="sg", zero_rated=True) == (0, 10000)

    # IRAS simplified tax invoice ceiling: <= S$1,000 (100000 cents)
    assert is_small_invoice(100000, country="sg") is True
    assert is_small_invoice(100001, country="sg") is False


def test_sg_low_value_imported_goods_classification() -> None:
    """Source: https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/consumers/gst-on-imported-low-value-goods"""
    at_limit = classify_sg_low_value_good(40000, import_mode="air", gst_registered_supplier=True)
    assert at_limit["channel"] == "point_of_purchase_gst"
    assert at_limit["gst_minor"] == 3600
    assert at_limit["gross_minor"] == 43600

    above_limit = classify_sg_low_value_good(40001, import_mode="post", gst_registered_supplier=True)
    assert above_limit["channel"] == "border_customs"
    assert above_limit["border_customs_collection"] is True

    sea_import = classify_sg_low_value_good(15000, import_mode="sea", gst_registered_supplier=True)
    assert sea_import["channel"] == "border_customs"

    non_gst = classify_sg_low_value_good(15000, import_mode="air", gst_registered_supplier=False)
    assert non_gst["channel"] == "border_customs"

    with pytest.raises(ValueError, match="import_mode"):
        classify_sg_low_value_good(10000, import_mode="rail", gst_registered_supplier=True)


def test_sg_unverified_withdrawal_rule_and_zero_sum_invariant() -> None:
    """Sources:
    - Compulsory GST registration S$1,000,000: https://www.iras.gov.sg/taxes/goods-services-tax-(gst)/gst-registration-deregistration/do-i-need-to-register-for-gst
    """
    pack = load_country_pack("sg")
    assert pack.rule_values("SG-GST-REG-")["gst_registration_threshold_minor"] == 100000000
    with pytest.raises(ValueError, match="SG-WITHDRAWAL-"):
        is_within_withdrawal_window(3, country="sg")
    assert verify_minor_unit_ledger_invariant(seed=42, ops=100, country="sg")["ledger_residual_minor"] == 0


def test_gb_official_vat_invoice_and_withdrawal_examples() -> None:
    """Sources:
    - VAT 20% / 5% / 0%: https://www.gov.uk/vat-rates
    - Compulsory VAT registration £90,000: https://www.gov.uk/register-for-vat
    - Simplified VAT invoice <= £250 incl. VAT (Notice 700/21): https://www.gov.uk/guidance/record-keeping-for-vat-notice-70021
    - Online/distance returns 14 days: https://www.gov.uk/accepting-returns-and-giving-refunds
    """
    pack = load_country_pack("gb")
    assert pack.country == "gb"
    assert pack.currency == "GBP"
    assert MultiCurrencyConfig.for_country("gb").base_currency == "GBP"
    assert pack.rule_values("GB-VAT-REG-")["vat_registration_threshold_minor"] == 9000000

    assert calculate_vat_minor_units(10000, country="gb") == (2000, 12000)
    assert calculate_vat_minor_units(10000, country="gb", reduced=True) == (500, 10500)
    assert calculate_vat_minor_units(10000, country="gb", zero_rated=True) == (0, 10000)
    assert is_small_invoice(25000, country="gb") is True
    assert is_small_invoice(25001, country="gb") is False
    assert is_within_withdrawal_window(14, country="gb") is True
    assert is_within_withdrawal_window(15, country="gb") is False


def test_gb_imported_goods_classification() -> None:
    """Source: https://www.gov.uk/goods-sent-from-abroad/tax-and-duty"""
    at_limit = classify_gb_imported_good(13500)
    assert at_limit["channel"] == "point_of_sale_vat"
    assert at_limit["vat_minor"] == 2700
    assert at_limit["gross_minor"] == 16200

    over_limit = classify_gb_imported_good(13501)
    assert over_limit["channel"] == "border_customs"
    assert over_limit["border_customs_collection"] is True

    excise = classify_gb_imported_good(5000, excise_good=True)
    assert excise["channel"] == "border_customs"

    with pytest.raises(ValueError, match="non-negative integer"):
        classify_gb_imported_good(-10)


def test_gb_ledger_invariant_and_missing_pack(tmp_path: Path) -> None:
    assert verify_minor_unit_ledger_invariant(seed=42, ops=100, country="gb")["ledger_residual_minor"] == 0
    with pytest.raises(ValueError, match="pack not found"):
        load_country_pack("gb", packs_dir=tmp_path / "missing-packs")
