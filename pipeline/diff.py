"""What changed between the published records and the new ones, by key."""
from __future__ import annotations

from .datasets import DATASETS

SHOWN = 50


def changes(name: str, old: list[dict] | None, new: list[dict]) -> dict:
    key = DATASETS[name].key
    before = {r[key]: r for r in old or []}
    after = {r[key]: r for r in new}
    added = sorted(set(after) - set(before), key=str)
    removed = sorted(set(before) - set(after), key=str)
    updated = []
    for k in sorted(set(before) & set(after), key=str):
        fields = sorted(f for f in set(before[k]) | set(after[k]) if before[k].get(f) != after[k].get(f))
        if fields:
            updated.append({"key": k, "fields": fields, "old": {f: before[k].get(f) for f in fields}, "new": {f: after[k].get(f) for f in fields}})
    return {"dataset": name, "added": len(added), "removed": len(removed), "updated": len(updated), "total": len(new),
            "share": round((len(added) + len(removed) + len(updated)) / max(1, len(before)), 4) if before else None,
            "examples": {"added": added[:SHOWN], "removed": removed[:SHOWN], "updated": updated[:SHOWN]}}
