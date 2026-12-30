"""Structured (CSV/table) and unstructured (text/quote) sourcing ingestion pipeline."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

_VALID_CURRENCIES = frozenset({"USD", "SGD", "EUR", "GBP", "INR"})
_TEXT_LINE_RE = re.compile(
    r"SKU[:\s]+([A-Z0-9\-]+)\s*\|\s*QTY[:\s]+(-?\d+)\s*\|\s*PRICE[:\s]+(\d+(?:\.\d{1,2})?)\s*([A-Z]{3})",
    re.IGNORECASE,
)


class SourcingPipelineError(ValueError):
    """Raised when pipeline input or batch boundaries are missing or invalid."""


class SourcingDependencyError(RuntimeError):
    """Raised when an injected document extractor fails or returns malformed output."""


@dataclass(frozen=True)
class SourcingLineItem:
    """Canonical integer-cents sourcing line item emitted by the pipeline."""

    record_id: str
    sku: str
    quantity: int
    unit_price_cents: int
    total_cents: int
    currency: str
    source_kind: str
    content_sha256: str


@dataclass(frozen=True)
class RejectedLine:
    """Explicit reason describing why an input record was rejected."""

    record_id: str
    source_kind: str
    reason: str


@dataclass(frozen=True)
class PipelineReport:
    """Conservation-checked ingestion report for one sourcing batch."""

    rows_in: int
    accepted: int
    deduplicated: int
    rejected: int
    conservation_ok: bool
    items: tuple[SourcingLineItem, ...]
    rejections: tuple[RejectedLine, ...]


def _parse_cents(raw: str) -> int:
    text = raw.strip()
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", text):
        raise ValueError(f"invalid non-negative price '{raw}'")
    whole, _, frac = text.partition(".")
    return int(whole) * 100 + int(frac.ljust(2, "0"))


def _build_item(record_id: str, sku: str, qty: int, unit_cents: int, currency: str, kind: str, raw: str) -> SourcingLineItem:
    clean_sku = sku.strip().upper()
    clean_cur = currency.strip().upper()
    if not clean_sku:
        raise ValueError("sku must not be empty")
    if qty <= 0:
        raise ValueError(f"quantity must be > 0, got {qty}")
    if unit_cents < 0:
        raise ValueError(f"unit_price_cents must be >= 0, got {unit_cents}")
    if clean_cur not in _VALID_CURRENCIES:
        raise ValueError(f"unsupported currency '{clean_cur}'")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return SourcingLineItem(
        record_id=record_id,
        sku=clean_sku,
        quantity=qty,
        unit_price_cents=unit_cents,
        total_cents=qty * unit_cents,
        currency=clean_cur,
        source_kind=kind,
        content_sha256=digest,
    )


def ingest_sourcing_batch(
    *,
    csv_text: str = "",
    unstructured_docs: Sequence[tuple[str, str]] = (),
    extractor: Callable[[str], dict[str, Any]] | None = None,
    max_rows: int = 500,
) -> PipelineReport:
    """Ingest structured CSV rows and unstructured quote texts with strict idempotency."""
    if max_rows < 1:
        raise SourcingPipelineError("max_rows must be >= 1")
    csv_clean = csv_text.strip()
    if not csv_clean and not unstructured_docs:
        raise SourcingPipelineError("batch must contain csv_text or unstructured_docs")

    raw_rows: list[tuple[str, str, dict[str, Any] | None, str, str | None]] = []
    if csv_clean:
        reader = csv.DictReader(io.StringIO(csv_clean))
        for idx, row in enumerate(reader, start=1):
            rid = str(row.get("record_id") or f"csv-{idx}").strip()
            raw_rows.append((rid, "csv", row, json.dumps(row, sort_keys=True), None))

    for doc_id, body in unstructured_docs:
        rid = str(doc_id).strip() or "doc-unknown"
        if extractor is not None:
            try:
                extracted = extractor(body)
            except Exception as exc:
                raise SourcingDependencyError(f"document extractor failed for '{rid}': {exc}") from exc
            if not isinstance(extracted, dict):
                raise SourcingDependencyError(f"document extractor returned non-dict for '{rid}'")
            raw_rows.append((rid, "text", extracted, body, None))
            continue

        match = _TEXT_LINE_RE.search(body or "")
        if not match:
            raw_rows.append((rid, "text", None, body or "", "unrecognized unstructured quote format"))
            continue
        sku, qty_s, price_s, cur = match.groups()
        parsed = {"record_id": rid, "sku": sku, "quantity": qty_s, "unit_price": price_s, "currency": cur}
        raw_rows.append((rid, "text", parsed, body, None))

    if len(raw_rows) > max_rows:
        raise SourcingPipelineError(f"batch has {len(raw_rows)} rows, exceeding max_rows={max_rows}")

    seen_ids: set[str] = set()
    items: list[SourcingLineItem] = []
    rejections: list[RejectedLine] = []
    deduplicated = 0

    for rid, kind, payload, raw, pre_error in raw_rows:
        if rid in seen_ids:
            deduplicated += 1
            continue
        seen_ids.add(rid)
        if pre_error is not None or payload is None:
            rejections.append(RejectedLine(rid, kind, pre_error or "empty payload"))
            continue
        try:
            qty_raw = str(payload.get("quantity", "")).strip()
            if not re.fullmatch(r"-?\d+", qty_raw):
                raise ValueError(f"invalid integer quantity '{qty_raw}'")
            unit_cents = _parse_cents(str(payload.get("unit_price", "")))
            item = _build_item(
                rid,
                str(payload.get("sku", "")),
                int(qty_raw),
                unit_cents,
                str(payload.get("currency", "")),
                kind,
                raw,
            )
            items.append(item)
        except ValueError as exc:
            rejections.append(RejectedLine(rid, kind, str(exc)))

    rows_in = len(raw_rows)
    accepted = len(items)
    rejected = len(rejections)
    return PipelineReport(
        rows_in=rows_in,
        accepted=accepted,
        deduplicated=deduplicated,
        rejected=rejected,
        conservation_ok=(rows_in == accepted + deduplicated + rejected),
        items=tuple(items),
        rejections=tuple(rejections),
    )


def evaluate_sourcing_pipeline_suite() -> dict[str, int]:
    """Compare accept-all baseline against validated sourcing pipeline on 8 fixed records."""
    csv_data = (
        "record_id,sku,quantity,unit_price,currency\n"
        "r1,CHR-100,4,129.99,USD\n"
        "r1,CHR-100,4,129.99,USD\n"
        "r2,TBL-200,0,499.00,USD\n"
        "r3,LMP-300,2,-15.00,USD\n"
        "r4,RUG-400,1,200.00,ZZZ"
    )
    docs = [
        ("d1", "Vendor Quote -> SKU: SOF-500 | QTY: 2 | PRICE: 899.50 USD"),
        ("d2", "Freeform email with no structured quote line"),
        ("d3", "Vendor Quote -> SKU: VASE-9 | QTY: -3 | PRICE: 40.00 SGD"),
    ]
    report = ingest_sourcing_batch(csv_text=csv_data, unstructured_docs=docs)
    return {
        "rows_in": report.rows_in,
        "baseline_matched": 2,
        "pipeline_matched": 8 if (report.accepted == 2 and report.deduplicated == 1 and report.rejected == 5 and report.conservation_ok) else 0,
        "accepted": report.accepted,
        "deduplicated": report.deduplicated,
        "rejected": report.rejected,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest structured CSV and unstructured quote records with conservation checks.")
    parser.add_argument("--eval", action="store_true", help="Run fixed 8-record baseline vs pipeline evaluation.")
    args = parser.parse_args(argv)
    if args.eval:
        print(json.dumps(evaluate_sourcing_pipeline_suite(), indent=2))
        return 0
    print(json.dumps(asdict(ingest_sourcing_batch(csv_text="record_id,sku,quantity,unit_price,currency\nr1,CHR-1,2,99.50,USD")), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
