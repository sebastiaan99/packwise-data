"""Visa requirements for Belgian passports from imorte/passport-index-data (MIT, scraped from passportindex.org).

Indicative only. Status changes are confirmed by the agent on the Belgian Foreign Affairs site before they are
trusted (task T5, phase P5). Until then the app shows this data with a link to the official travel advice.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from ..core import Context

SOURCE_ID = "passport-index"
BASE = "https://raw.githubusercontent.com/imorte/passport-index-data/main/"
PASSPORT = "be"
STATUSES = {"visa free", "visa on arrival", "eta", "e-visa", "visa required", "no admission"}


def fetch(ctx: Context) -> Path:
    path = ctx.save(SOURCE_ID, "passport-index.json", BASE + "passport-index.json")
    ctx.save(SOURCE_ID, "README.md", BASE + "README.md")
    return path


def parse(raw: Path, **_) -> list[dict]:
    data = json.loads(raw.read_text(encoding="utf-8"))
    # The README shows lowercase codes, the file itself has uppercase ones: accept both.
    passport = next(value for key, value in data.items() if key.lower() == PASSPORT)
    records = []
    for code, entry in passport.items():
        status = str(entry.get("status", "")).strip().lower()
        if status == "-1" or code.lower() == PASSPORT:
            continue
        days = entry.get("days")
        records.append({"country": code.upper(), "status": status, "days": int(days) if days not in (None, "", -1) else None})
    return sorted(records, key=lambda r: r["country"])


def meta(raw: Path) -> dict:
    """The date the source says it was last updated, from its README."""
    readme = raw.with_name("README.md")
    match = re.search(r"Last updated:\s*\**\s*(\d{1,2} \w+ \d{4})", readme.read_text(encoding="utf-8")) if readme.exists() else None
    return {"sourceDate": datetime.strptime(match.group(1), "%d %B %Y").date().isoformat()} if match else {}
