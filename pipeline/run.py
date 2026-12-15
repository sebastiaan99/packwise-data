"""One run: ingest what is due, build, validate, diff, and write site/."""
from __future__ import annotations

import json
import time
import traceback
import urllib.error
from datetime import datetime
from pathlib import Path

from .core import BASE_URL, BUILD, CADENCE_DAYS, Context, download, iso
from .datasets import DATASETS
from .diff import changes
from .policy import Item, apply as decide, decisions
from .publish import Live, Outcome, Release, assemble, read_json
from .validate import problems


def live_site(base: str = BASE_URL, fetch=download) -> Live:
    """The published site over HTTP, or a local folder (tests, dry runs). Missing files are None."""
    if not base.startswith("http"):
        root = Path(base)
        return lambda path: (root / path).read_bytes() if (root / path).is_file() else None

    def get(path: str) -> bytes | None:
        try:
            return fetch(base + path)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise
    return get


def is_due(checked_at: str | None, cadence: str, now: datetime) -> bool:
    if not checked_at:
        return True
    age = (now - datetime.fromisoformat(checked_at.replace("Z", "+00:00"))).total_seconds()
    # A few hours of slack, so a daily schedule doesn't skip a day when a run starts a bit earlier.
    return age >= CADENCE_DAYS.get(cadence, 7) * 86400 - 6 * 3600


def envelope(name: str, records: list[dict], meta: dict, now: datetime, today: str) -> dict:
    dataset = DATASETS[name]
    extra = {"asOf": meta["asOf"]} if "asOf" in meta else {}
    dates = meta.get("sourceDates") or {dataset.sources[0]: meta.get("sourceDate") or meta.get("asOf") or today}
    return {"dataset": name, "schemaVersion": dataset.schema_version, "version": 1, "builtAt": iso(now),
            "sources": list(dataset.sources), "license": dataset.license, "sourceDates": dates, **extra, "records": records}


def run(ctx: Context, live: Live, site: Path, now: datetime, force: bool = False, only: set[str] | None = None, strict: bool = True) -> tuple[Release, dict[str, Outcome]]:
    manifest = read_json(live, "v1/manifest.json") or {}
    state = read_json(live, "v1/state.json") or {}
    waiting = [Item(**i) for i in (read_json(live, "v1/quarantine.json") or {}).get("items", [])]
    decided = decisions()
    current: dict[str, list[dict] | None] = {}
    outcomes: dict[str, Outcome] = {}
    for name, dataset in DATASETS.items():
        entry = manifest.get("datasets", {}).get(name)
        published = read_json(live, f"v1/{entry['path']}") if entry else None
        previous = published["records"] if published else None
        current[name] = previous
        due = (force or entry is None or is_due(state.get(name, {}).get("checkedAt"), dataset.cadence, now)
               or bool(dataset.incomplete and dataset.incomplete(previous, current)))
        if (only and name not in only) or not due:
            outcomes[name] = Outcome(name)
            continue
        outcome = Outcome(name, checked=True)
        outcomes[name] = outcome
        started = time.monotonic()
        print(f"{name}: reading", flush=True)
        try:
            result = dataset.build(ctx, current, previous)
            records, meta = result.records, result.meta
            outcome.notes = list(meta.get("notes") or [])
            built = envelope(name, records, meta, now, ctx.today.isoformat())
            found = problems(built, previous, current, strict=strict)
            if found:
                outcome.error = "; ".join(found)
                continue
            verdict = decide(name, dataset.key, previous, records, ctx.today, {i.id: i for i in waiting if i.dataset == name}, decided)
            built["records"] = verdict.records
            outcome.envelope, outcome.held, outcome.applied, outcome.first = built, verdict.held, verdict.applied, previous is None
            outcome.changes = changes(name, previous, verdict.records)
            current[name] = verdict.records
        except Exception as error:  # one broken source must not stop the others
            outcome.error = f"{type(error).__name__}: {error}"
            traceback.print_exc()
        finally:
            took = time.monotonic() - started
            print(f"{name}: {'failed' if outcome.error else 'ok'} in {took:.0f} s", flush=True)
            if took > 120:
                outcome.notes.append(f"took {took / 60:.1f} minutes")
    release = assemble(outcomes, live, site, now)
    write_report(release, outcomes)
    return release, outcomes


def write_report(release: Release, outcomes: dict[str, Outcome]) -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "changes.json").write_text(json.dumps({name: o.changes for name, o in outcomes.items() if o.changes}, indent=1, default=str))


def report_markdown(release: Release, outcomes: dict[str, Outcome]) -> str:
    lines = ["| Dataset | Read | Result | Added | Removed | Changed |", "|---|---|---|---|---|---|"]
    for name, o in outcomes.items():
        c = o.changes or {}
        result = "failed: " + o.error[:150] if o.error else ("new version" if name in release.changed else "unchanged" if o.checked else "not due")
        result += f", {len(o.held)} waiting for review" if o.held else ""
        lines.append(f"| {name} | {'yes' if o.checked else 'no'} | {result} | {c.get('added', '')} | {c.get('removed', '')} | {c.get('updated', '')} |")
    notes = [f"- **{name}**: {note}" for name, o in outcomes.items() for note in o.notes[:15]]
    notes.append(f"- Manifest {'signed' if release.signed else 'NOT signed (PW_SIGNING_KEY is not set)'}; {release.held} changes waiting for review.")
    return "\n".join(lines) + "\n" + ("\n**Notes**\n\n" + "\n".join(notes) + "\n" if notes else "")
