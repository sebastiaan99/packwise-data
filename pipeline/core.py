"""Paths, downloads and small helpers shared by every step of the pipeline."""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "schemas"
CURATED = ROOT / "data" / "curated"
RAW = ROOT / "data" / "raw"
BUILD = ROOT / "data" / "build"
SITE = ROOT / "site"

BASE_URL = "https://sebastiaan99.github.io/packwise-data/"
USER_AGENT = "PackWiseDataBot/1.0 (+https://sebastiaan99.github.io/packwise-data)"

Fetcher = Callable[[str], bytes]


def download(url: str, attempts: int = 4) -> bytes:
    """GET with a descriptive User-Agent and exponential backoff. Raises after the last attempt."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code == 429:
                # Open-Meteo says which limit: waiting helps for the minute limit, not for the hour or the day.
                error.limit = error.read()[:300].decode("utf-8", "replace")
                if "Hourly" in error.limit or "Daily" in error.limit:
                    raise
            if error.code < 500 and error.code != 429 or attempt == attempts - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == attempts - 1:
                raise
        time.sleep(2 ** attempt * 3)
    raise RuntimeError("unreachable")


@dataclass
class Context:
    """What an ingest module may use: where to put raw files, how to download, and today's date."""
    today: date = field(default_factory=lambda: datetime.now(timezone.utc).date())
    fetch: Fetcher = download
    raw: Path = RAW
    # Waits between calls to the same API. Tests pass a function that does nothing.
    pause: Callable[[float], None] = time.sleep
    # time.monotonic() moment by which the run must be done; datasets built a part per run stop in time.
    deadline: float | None = None

    def time_left(self) -> float:
        return float("inf") if self.deadline is None else self.deadline - time.monotonic()

    def json(self, url: str):
        return json.loads(self.fetch(url))

    def sparql(self, query: str) -> list[dict]:
        """Wikidata Query Service rows as {variable: value}. Pinned property ids live in the module that asks."""
        rows = self.json("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(query))["results"]["bindings"]
        return [{key: cell["value"] for key, cell in row.items()} for row in rows]

    def save(self, source_id: str, name: str, url: str) -> Path:
        folder = self.raw / source_id / self.today.isoformat()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(self.fetch(url))
        return path


def canonical(value) -> bytes:
    """The same records always give the same bytes, whatever the order of keys."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sources() -> dict[str, dict]:
    """sources.yaml by source id."""
    registry = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
    return {source["id"]: source for source in registry["sources"]}


CADENCE_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 91, "half-yearly": 182, "yearly": 365}
