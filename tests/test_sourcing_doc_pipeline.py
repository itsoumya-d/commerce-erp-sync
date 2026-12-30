"""Tests for structured CSV and unstructured quote sourcing ingestion pipeline."""

from __future__ import annotations

import json

import pytest

from commerceerp.sourcing_doc_pipeline import (
    SourcingDependencyError,
    SourcingPipelineError,
    evaluate_sourcing_pipeline_suite,
    ingest_sourcing_batch,
    main,
)


def test_normal_case_csv_and_unstructured_quote_ingested_in_integer_cents() -> None:
    report = ingest_sourcing_batch(
        csv_text="record_id,sku,quantity,unit_price,currency\nr1,CHR-10,3,19.99,USD\nr1,CHR-10,3,19.99,USD",
        unstructured_docs=[("d1", "SKU: TBL-20 | QTY: 2 | PRICE: 250.50 SGD")],
    )
    assert report.rows_in == 3
    assert report.accepted == 2
    assert report.deduplicated == 1
    assert report.rejected == 0
    assert report.items[0].total_cents == 5997
    assert report.items[1].total_cents == 50100
    assert report.conservation_ok is True


def test_empty_batch_raises_pipeline_error() -> None:
    with pytest.raises(SourcingPipelineError, match="must contain"):
        ingest_sourcing_batch(csv_text="   ", unstructured_docs=())


def test_malformed_rows_rejected_with_clear_reasons() -> None:
    report = ingest_sourcing_batch(
        csv_text=(
            "record_id,sku,quantity,unit_price,currency\n"
            "m1,,2,10.00,USD\n"
            "m2,SKU-1,abc,10.00,USD\n"
            "m3,SKU-2,2,-5.00,USD\n"
            "m4,SKU-3,2,10.00,XYZ"
        ),
        unstructured_docs=[("m5", "corrupted PDF text extract")],
    )
    assert report.accepted == 0
    assert report.rejected == 5
    reasons = " | ".join(r.reason for r in report.rejections)
    assert "sku" in reasons
    assert "quantity" in reasons
    assert "price" in reasons
    assert "currency" in reasons
    assert "unrecognized" in reasons


def test_boundary_max_rows_and_zero_quantity() -> None:
    with pytest.raises(SourcingPipelineError, match="max_rows"):
        ingest_sourcing_batch(
            csv_text="record_id,sku,quantity,unit_price,currency\na,S1,1,1.00,USD\nb,S2,1,2.00,USD",
            max_rows=1,
        )
    with pytest.raises(SourcingPipelineError, match=">= 1"):
        ingest_sourcing_batch(
            csv_text="record_id,sku,quantity,unit_price,currency\na,S1,1,1.00,USD",
            max_rows=0,
        )
    zero_qty = ingest_sourcing_batch(csv_text="record_id,sku,quantity,unit_price,currency\nz1,S1,0,1.00,USD")
    assert zero_qty.accepted == 0
    assert zero_qty.rejected == 1


def test_extractor_dependency_failure_raises_clear_error() -> None:
    def _timeout(_: str) -> dict[str, object]:
        raise TimeoutError("document OCR service timed out")

    with pytest.raises(SourcingDependencyError, match="timed out"):
        ingest_sourcing_batch(unstructured_docs=[("doc-9", "raw")], extractor=_timeout)

    with pytest.raises(SourcingDependencyError, match="non-dict"):
        ingest_sourcing_batch(unstructured_docs=[("doc-10", "raw")], extractor=lambda _: "bad")  # type: ignore[arg-type,return-value]


def test_property_row_conservation_and_integer_totals() -> None:
    report = ingest_sourcing_batch(
        csv_text="record_id,sku,quantity,unit_price,currency\nx1,A,2,10.25,USD\nx1,A,2,10.25,USD\nx2,B,-1,10.00,USD",
        unstructured_docs=[("u1", "SKU: C | QTY: 4 | PRICE: 5.01 EUR"), ("u2", "bad text")],
    )
    assert report.rows_in == report.accepted + report.deduplicated + report.rejected
    assert report.conservation_ok is True
    for item in report.items:
        assert isinstance(item.unit_price_cents, int)
        assert item.total_cents == item.quantity * item.unit_price_cents


def test_cli_eval_reports_baseline_vs_pipeline(capsys: pytest.CaptureFixture[str]) -> None:
    stats = evaluate_sourcing_pipeline_suite()
    assert stats["baseline_matched"] == 2
    assert stats["pipeline_matched"] == 8

    code = main(["--eval"])
    out = capsys.readouterr().out
    assert code == 0
    assert json.loads(out)["pipeline_matched"] == 8
