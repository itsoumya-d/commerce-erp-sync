from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from commerceerp.api import create_app
from commerceerp.source_freshness import check_source_freshness

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import watch


def _make_lock(tmp_path: Path, page: Path) -> Path:
    lock = tmp_path / "sources.lock.json"
    lock.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "country": "de",
                        "rule_id": "DE-VAT-001",
                        "url": f"file://{page}",
                        "checked_on": "2026-12-11",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return lock


def test_changed_fixture_writes_exactly_one_dated_file(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html><body><p>VAT standard 19%</p></body></html>", encoding="utf-8")
    lock = _make_lock(tmp_path, page)
    watch_dir = tmp_path / "watch"
    fetcher = watch.make_fetcher(allow_file_urls=True)

    first = watch.run_watch(lock, watch_dir, fetcher, today_str="2026-12-30")
    assert first["checked"] == 1
    assert first["changed"] == 0
    assert first["errors"] == 0

    page.write_text("<html><body><p>VAT standard 20%</p></body></html>", encoding="utf-8")
    second = watch.run_watch(lock, watch_dir, fetcher, today_str="2026-12-31")
    assert second["changed"] == 1
    dated = watch_dir / "de" / "2026-12-31.json"
    assert dated.is_file()
    payload = json.loads(dated.read_text(encoding="utf-8"))
    assert len(payload["changes"]) == 1
    assert payload["changes"][0]["old_hash"] != payload["changes"][0]["new_hash"]


def test_unchanged_fixture_writes_no_dated_file(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html><body><p>Stable line</p></body></html>", encoding="utf-8")
    lock = _make_lock(tmp_path, page)
    watch_dir = tmp_path / "watch"
    fetcher = watch.make_fetcher(allow_file_urls=True)

    watch.run_watch(lock, watch_dir, fetcher, today_str="2026-12-30")
    second = watch.run_watch(lock, watch_dir, fetcher, today_str="2026-12-31")
    assert second["changed"] == 0
    assert not (watch_dir / "de").exists()


def test_fetch_error_is_isolated_and_cli_exits_zero(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.html"
    lock = _make_lock(tmp_path, missing)
    watch_dir = tmp_path / "watch"

    code = watch.main(
        [
            "--lock",
            str(lock),
            "--watch-dir",
            str(watch_dir),
            "--date",
            "2026-12-31",
            "--allow-file-urls",
        ]
    )
    assert code == 0
    latest = json.loads((watch_dir / "latest.json").read_text(encoding="utf-8"))
    entry = latest["sources"][f"file://{missing}"]
    assert entry["status"] == "error"


def test_empty_and_malformed_lock_fail_clearly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        watch.run_watch(tmp_path / "missing.json", tmp_path / "watch", lambda _: "")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"not_sources": []}), encoding="utf-8")
    with pytest.raises(TypeError, match="sources"):
        watch.run_watch(bad, tmp_path / "watch", lambda _: "")


def test_runtime_freshness_warns_when_source_newer_than_rule(tmp_path: Path) -> None:
    watch_file = tmp_path / "latest.json"
    watch_file.write_text(
        json.dumps(
            {
                "checked_on": "2026-12-31",
                "sources": {
                    "https://www.gesetze-im-internet.de/ustg_1980/__12.html": {
                        "country": "de",
                        "rule_ids": ["DE-VAT-001"],
                        "last_changed_on": "2026-12-31",
                        "status": "ok",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    result = check_source_freshness(
        country="de", timezone="Europe/Berlin", watch_file=watch_file
    )
    assert result["country"] == "de"
    assert result["timezone"] == "Europe/Berlin"
    assert result["stale_count"] == 1
    assert "DE-VAT-001" in result["warnings"][0]


def test_freshness_endpoint_returns_timezone_and_warnings() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/v1/freshness", params={"country": "de", "tz": "Europe/Berlin"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["country"] == "de"
    assert body["timezone"] == "Europe/Berlin"
    assert isinstance(body["warnings"], list)
