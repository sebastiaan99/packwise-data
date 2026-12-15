"""Euro foreign exchange reference rates of the European Central Bank, through Frankfurter (no key, MIT software)."""
from __future__ import annotations

import json
from pathlib import Path

from ..core import Context

SOURCE_ID = "frankfurter-ecb"
URL = "https://api.frankfurter.dev/v2/rates?providers=ecb"


def fetch(ctx: Context) -> Path:
    return ctx.save(SOURCE_ID, "rates.json", URL)


def parse(raw: Path, **_) -> list[dict]:
    rows = json.loads(raw.read_text(encoding="utf-8"))
    return sorted(({"currency": row["quote"], "perEUR": float(row["rate"])} for row in rows if row["base"] == "EUR" and row["quote"] != "EUR"),
                  key=lambda r: r["currency"])


def meta(raw: Path) -> dict:
    """The day the ECB published these rates."""
    dates = sorted({row["date"] for row in json.loads(raw.read_text(encoding="utf-8"))})
    return {"asOf": dates[-1]} if dates else {}
