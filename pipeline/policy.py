"""Per change: publish now, or hold in quarantine until someone approves it.

Rules (docs: PIPELINE §2 "Auto-publish?" and §4.4):
- Safety first: a visa status change, a destination removed, a route added or removed (until the agent confirmed it),
  a plug type or driving side changed, a price level or charging price that jumps more than 25 %.
- Bulk guard: when one dataset changes a lot at once (airports and stations 2 %, night trains 10 %, destinations 5 %,
  the rest 50 changes), the whole batch waits. Some datasets change a lot by nature (holidays each year, climate while
  it is being built) and have no bulk guard.
- Held changes are published as "waiting for review" in quarantine.json but not applied; the published data keeps the
  old value. They expire after 60 days. Decisions live in state/decisions.json (and, from phase P4, come from the app).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta

from .core import ROOT, canonical, sha256

EXPIRES_DAYS = 60
BULK_SHARE = {"airports": 0.02, "stations": 0.02, "trainsNight": 0.10, "destinations": 0.05}
BULK_COUNT = 50
NO_BULK_GUARD = {"holidays", "climate", "sea", "fx", "fuel"}
JUMP = 0.25


@dataclass
class Item:
    """One held change."""
    id: str
    dataset: str
    op: str
    key: str
    reason: str
    old: dict | None
    new: dict | None
    firstSeen: str
    expiresAt: str


@dataclass
class Result:
    records: list[dict]
    held: list[Item] = field(default_factory=list)
    applied: list[dict] = field(default_factory=list)  # {op, key, old, new} of what was published


def change_id(dataset: str, key, new: dict | None, op: str) -> str:
    """Stable for the same proposed change: a different new value is a different change."""
    return f"{dataset}:{op}:{key}:{sha256(canonical(new))[:10]}"


def decisions() -> dict[str, set[str]]:
    path = ROOT / "state" / "decisions.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {"approve": set(data.get("approve", [])), "reject": set(data.get("reject", []))}


def substantive(dataset: str, old: dict, new: dict) -> bool:
    """A country whose only change is a "verified" flag is not a change people need to review."""
    if dataset != "countries":
        return True
    strip = lambda record: {k: (v.get("value") if isinstance(v, dict) and "verified" in v else v) for k, v in record.items()}  # noqa: E731
    return strip(old) != strip(new)


def relative(old: float | None, new: float | None) -> float:
    if not old or new is None:
        return 0.0
    return abs(new / old - 1)


def risky(dataset: str, op: str, old: dict | None, new: dict | None) -> str | None:
    """Why this single change must wait, or None."""
    if dataset == "visa_BE" and op != "add" and (op == "remove" or old["status"] != new["status"]):
        return "visa status changes are confirmed on the Belgian Foreign Affairs site first"
    if dataset == "destinations" and op == "remove":
        return "destinations are never removed without a review"
    if dataset == "routes" and op in ("add", "remove") and not (new or {}).get("confirmedBy"):
        return "route not yet confirmed on the airport or airline site"
    if dataset == "countries" and op == "update":
        for field_name in ("plugTypes", "drivingSide"):
            if old[field_name]["value"] != new[field_name]["value"]:
                return f"{field_name} changed"
    if dataset == "priceLevels" and op == "update" and abs(new["general"] - old["general"]) > 25:
        return "price level moves more than 25 points"
    if dataset == "evCharging" and op == "update":
        if any(relative(old.get(f), new.get(f)) > JUMP for f in ("acMedianPerKwh", "dcMedianPerKwh", "hpcMedianPerKwh", "homePerKwh")):
            return "a charging price moves more than 25 %"
    return None


def apply(dataset: str, key: str, old_records: list[dict] | None, new_records: list[dict], today: date,
          known: dict[str, dict] | None = None, decided: dict[str, set[str]] | None = None) -> Result:
    """The records to publish and the changes held back. `known` are the held items of the previous run (by id)."""
    if old_records is None:
        return Result(new_records)  # a first release has nothing to compare with
    decided = decided or {"approve": set(), "reject": set()}
    known = known or {}
    before = {r[key]: r for r in old_records}
    after = {r[key]: r for r in new_records}
    changes = [("add", k, None, after[k]) for k in after if k not in before]
    changes += [("remove", k, before[k], None) for k in before if k not in after]
    changes += [("update", k, before[k], after[k]) for k in after if k in before and canonical(before[k]) != canonical(after[k])]
    counted = [c for c in changes if c[0] != "update" or substantive(dataset, c[2], c[3])]
    share = len(counted) / max(1, len(before))
    limit = BULK_SHARE.get(dataset)
    bulk = dataset not in NO_BULK_GUARD and (share > limit if limit is not None else len(counted) > BULK_COUNT)

    held, applied, hold_keys = [], [], set()
    for op, k, old, new in changes:
        identifier = change_id(dataset, k, new, op)
        if identifier in decided["reject"]:
            hold_keys.add(k)
            continue
        reason = None if identifier in decided["approve"] else (
            f"{len(counted)} changes at once ({share:.0%}); the whole batch waits" if bulk and (op != "update" or substantive(dataset, old, new))
            else risky(dataset, op, old, new))
        if reason:
            earlier = known.get(identifier)
            first = earlier.firstSeen if earlier else today.isoformat()
            if date.fromisoformat(first) + timedelta(days=EXPIRES_DAYS) <= today:
                hold_keys.add(k)  # expired: dropped from the review list, never applied
                continue
            held.append(Item(identifier, dataset, op, str(k), reason, old, new, first, (date.fromisoformat(first) + timedelta(days=EXPIRES_DAYS)).isoformat()))
            hold_keys.add(k)
        else:
            applied.append({"op": op, "key": k, "old": old, "new": new})

    records = []
    for record in new_records:
        k = record[key]
        if k not in hold_keys:
            records.append(record)
        elif k in before:
            records.append(before[k])  # held update: the old value stays
    records += [before[k] for k in before if k not in after and k in hold_keys]  # held removal: stays published
    return Result(records, held, applied)
