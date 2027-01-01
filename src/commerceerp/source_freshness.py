"""Runtime freshness checker comparing country rule packs against watch/latest.json."""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .country_packs import DEFAULT_PACKS_DIR, load_country_pack

DEFAULT_WATCH_FILE = Path(__file__).resolve().parents[2] / "watch" / "latest.json"


@dataclass(frozen=True)
class RuntimeSettings:
    country: str
    timezone: str


def get_runtime_settings(
    country: str | None = None, timezone: str | None = None
) -> RuntimeSettings:
    """Resolve country and timezone from arguments, environment, or system default."""
    resolved_country = (country or os.getenv("COMMERCE_COUNTRY") or "nz").strip().lower()
    sys_tz = dt.datetime.now().astimezone().tzname() or "UTC"
    resolved_tz = (timezone or os.getenv("COMMERCE_TIMEZONE") or sys_tz).strip()
    return RuntimeSettings(country=resolved_country, timezone=resolved_tz)


def check_source_freshness(
    *,
    country: str | None = None,
    timezone: str | None = None,
    packs_dir: Path | None = None,
    watch_file: Path | None = None,
) -> dict[str, Any]:
    """Compare country pack rule dates with watch/latest.json and report stale warnings."""
    settings = get_runtime_settings(country=country, timezone=timezone)
    pack = load_country_pack(settings.country, packs_dir=packs_dir or DEFAULT_PACKS_DIR)
    latest_path = Path(watch_file) if watch_file is not None else DEFAULT_WATCH_FILE

    warnings: list[str] = []
    if not latest_path.is_file():
        return {
            "country": settings.country,
            "timezone": settings.timezone,
            "checked_on": None,
            "warnings": warnings,
            "stale_count": 0,
            "watch_present": False,
        }

    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    sources: dict[str, Any] = latest.get("sources", {})
    for rule in pack.rules:
        entry = sources.get(rule.source_url)
        if not isinstance(entry, dict):
            continue
        last_changed = str(entry.get("last_changed_on") or "").strip()
        if last_changed and last_changed > rule.checked_on:
            warnings.append(
                f"Rule {rule.id} ({rule.checked_on}) is older than source change on "
                f"{last_changed}: {rule.source_url}"
            )

    return {
        "country": settings.country,
        "timezone": settings.timezone,
        "checked_on": latest.get("checked_on"),
        "warnings": warnings,
        "stale_count": len(warnings),
        "watch_present": True,
    }
