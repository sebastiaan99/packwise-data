"""Types shared by the ingest modules and the dataset registry."""
from __future__ import annotations

from dataclasses import dataclass, field
from types import ModuleType
from typing import Callable

from .core import Context

Current = dict[str, list[dict] | None]  # records of every dataset as far as known in this run


@dataclass
class Built:
    records: list[dict]
    meta: dict = field(default_factory=dict)  # asOf, sourceDates {source id: date}, notes for the run report


def single(module: ModuleType, inputs: Callable[[Current], dict] = lambda current: {}):
    """A dataset with one source module: fetch, parse, meta."""
    def build(ctx: Context, current: Current, previous: list[dict] | None) -> Built:
        raw = module.fetch(ctx)
        meta = module.meta(raw) if hasattr(module, "meta") else {}
        dates = meta.pop("sourceDates", None) or {module.SOURCE_ID: meta.pop("sourceDate", None) or meta.get("asOf") or ctx.today.isoformat()}
        return Built(module.parse(raw, **inputs(current)), {**meta, "sourceDates": dates})
    return build
