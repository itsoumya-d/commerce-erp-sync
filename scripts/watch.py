#!/usr/bin/env python3
"""Daily watcher for official statutory URLs pinned in sources.lock.json."""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import re
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

IGNORED_TAGS = {"script", "style", "noscript", "svg"}
BLOCK_TAGS = {
    "p",
    "div",
    "li",
    "tr",
    "td",
    "th",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "section",
    "article",
    "br",
    "hr",
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in IGNORED_TAGS:
            self._skip += 1
        elif self._skip == 0 and t in BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in IGNORED_TAGS and self._skip > 0:
            self._skip -= 1
        elif self._skip == 0 and t in BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip == 0 and data:
            self._parts.append(data)

    def lines(self) -> list[str]:
        out: list[str] = []
        for raw in "".join(self._parts).splitlines():
            clean = re.sub(r"\s+", " ", raw).strip()
            if clean:
                out.append(clean)
        return out


def normalize_html_to_lines(raw_html: str) -> list[str]:
    """Strip HTML tags and collapse whitespace into normalized text lines."""
    parser = _TextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.lines()


def hash_lines(lines: list[str]) -> str:
    """Return SHA-256 hex digest over normalized text lines."""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def make_fetcher(
    timeout: float = 15.0, allow_file_urls: bool = False
) -> Callable[[str], str]:
    """Build a stdlib URL fetcher with optional file:// support for offline fixtures."""

    def _fetch(url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme == "file":
            if not allow_file_urls:
                raise ValueError("file:// URLs require --allow-file-urls")
            return Path(parsed.path).read_text(encoding="utf-8")
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(f"unsupported URL scheme: {parsed.scheme}")
        req = Request(url, headers={"User-Agent": "commerce-erp-sync-watch/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")

    return _fetch


def _group_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for item in entries:
        url = str(item.get("url") or item.get("source_url") or "").strip()
        if not url:
            continue
        if url not in grouped:
            grouped[url] = {
                "url": url,
                "country": str(item.get("country", "")).strip().lower() or "unknown",
                "rule_ids": [],
                "checked_on": str(item.get("checked_on", "")).strip() or None,
            }
        rid = str(item.get("rule_id", "")).strip()
        if rid and rid not in grouped[url]["rule_ids"]:
            grouped[url]["rule_ids"].append(rid)
        co = str(item.get("checked_on", "")).strip()
        if co and (
            grouped[url]["checked_on"] is None or co < grouped[url]["checked_on"]
        ):
            grouped[url]["checked_on"] = co
    return list(grouped.values())


def _write_change(
    watch_dir: Path, country: str, run_date: str, record: dict[str, Any]
) -> Path:
    target_dir = watch_dir / country
    target_dir.mkdir(parents=True, exist_ok=True)
    dated_path = target_dir / f"{run_date}.json"
    existing: list[dict[str, Any]] = []
    if dated_path.exists():
        loaded = json.loads(dated_path.read_text(encoding="utf-8"))
        if isinstance(loaded.get("changes"), list):
            existing = loaded["changes"]
    filtered = [c for c in existing if c.get("url") != record["url"]]
    filtered.append(record)
    dated_path.write_text(
        json.dumps({"date": run_date, "country": country, "changes": filtered}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return dated_path


def run_watch(
    lock_path: Path,
    watch_dir: Path,
    fetcher: Callable[[str], str],
    today_str: str | None = None,
) -> dict[str, Any]:
    """Run one watch cycle; never fails on individual URL errors."""
    if not lock_path.is_file():
        raise FileNotFoundError(f"sources lock file not found: {lock_path}")
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    if not isinstance(lock_data, dict) or not isinstance(
        lock_data.get("sources"), list
    ):
        raise TypeError("sources lock file must be a JSON object with a 'sources' list")

    run_date = today_str or dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    entries = _group_entries(lock_data["sources"])
    watch_dir.mkdir(parents=True, exist_ok=True)
    latest_path = watch_dir / "latest.json"
    prior_sources: dict[str, Any] = {}
    if latest_path.exists():
        prior_data = json.loads(latest_path.read_text(encoding="utf-8"))
        if isinstance(prior_data.get("sources"), dict):
            prior_sources = prior_data["sources"]

    next_sources: dict[str, Any] = {}
    changed = 0
    errors = 0
    change_files: list[str] = []

    for item in entries:
        url = item["url"]
        country = item["country"]
        prev = prior_sources.get(url, {})
        prev_hash = prev.get("content_sha256")
        prev_lines = prev.get("lines") if isinstance(prev.get("lines"), list) else []
        last_changed = prev.get("last_changed_on") or item["checked_on"]

        try:
            lines = normalize_html_to_lines(fetcher(url))
            new_hash = hash_lines(lines)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            errors += 1
            next_sources[url] = {
                "country": country,
                "rule_ids": item["rule_ids"],
                "content_sha256": prev_hash,
                "last_changed_on": last_changed,
                "last_checked_on": run_date,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "lines": prev_lines,
            }
            continue

        if prev_hash and new_hash != prev_hash:
            changed += 1
            diff = [
                ln
                for ln in difflib.unified_diff(prev_lines, lines, lineterm="", n=0)
                if ln.startswith(("+", "-"))
                and not ln.startswith(("+++", "---"))
            ]
            path = _write_change(
                watch_dir,
                country,
                run_date,
                {
                    "url": url,
                    "rule_ids": item["rule_ids"],
                    "old_hash": prev_hash,
                    "new_hash": new_hash,
                    "changed_lines": diff[:40],
                },
            )
            change_files.append(str(path))
            last_changed = run_date

        next_sources[url] = {
            "country": country,
            "rule_ids": item["rule_ids"],
            "content_sha256": new_hash,
            "last_changed_on": last_changed,
            "last_checked_on": run_date,
            "status": "ok",
            "lines": lines[:250],
        }

    latest_path.write_text(
        json.dumps({"checked_on": run_date, "sources": next_sources}, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "date": run_date,
        "checked": len(entries),
        "changed": changed,
        "errors": errors,
        "change_files": change_files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Watch official sources in sources.lock.json")
    parser.add_argument("--lock", default="sources.lock.json")
    parser.add_argument("--watch-dir", default="watch")
    parser.add_argument("--date", default=None)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--allow-file-urls", action="store_true")
    args = parser.parse_args(argv)
    summary = run_watch(
        lock_path=Path(args.lock),
        watch_dir=Path(args.watch_dir),
        fetcher=make_fetcher(timeout=args.timeout, allow_file_urls=args.allow_file_urls),
        today_str=args.date,
    )
    print(
        f"watch date={summary['date']} checked={summary['checked']} "
        f"changed={summary['changed']} errors={summary['errors']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
