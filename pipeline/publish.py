"""Writes the site/ folder that GitHub Pages serves.

The live site is the memory of the pipeline: the manifest says which version of each dataset is out, state.json
when each source was last checked, versions.json which older files are kept. Nothing about versions is committed
to the repository, so a daily run never has to push.

    site/v1/manifest.json                 the release, with sha256 of every file
    site/v1/data/<name>.v<N>.json          immutable; the last 5 versions stay online
    site/v1/data/<name>.latest.json        the same bytes as the current version
    site/v1/state.json, versions.json     bookkeeping for the next run
    site/v1/quarantine.json               changes waiting for a human (filled from phase P3)
    site/index.html, LICENSES.html        for people
"""
from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from dataclasses import asdict

from . import changelog, signing
from .core import canonical, iso, sha256, sources
from .datasets import DATASETS
from .policy import Item

KEEP_VERSIONS = 5
MANIFEST_VERSION = 1
MIN_APP_VERSION = "1.0.0"

Live = Callable[[str], bytes | None]  # path under the site root → bytes, or None when it isn't there


@dataclass
class Outcome:
    """One dataset in one run."""
    name: str
    envelope: dict | None = None      # freshly built and validated
    checked: bool = False             # the source was read in this run
    error: str | None = None
    changes: dict | None = None
    notes: list[str] = field(default_factory=list)
    held: list[Item] = field(default_factory=list)      # waiting for review (policy)
    applied: list[dict] = field(default_factory=list)   # what was published, for the release notes
    first: bool = False                                  # first release of this dataset


@dataclass
class Release:
    changed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    manifest: dict | None = None
    held: int = 0
    signed: bool = False


def content_hash(envelope: dict) -> str:
    """What the data says, without the moment it was built or read: an unchanged source keeps its version."""
    return sha256(canonical({"records": envelope["records"], "asOf": envelope.get("asOf")}))


def encode(envelope: dict) -> bytes:
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def read_json(live: Live, path: str) -> dict | None:
    data = live(path)
    return json.loads(data) if data else None


def assemble(outcomes: dict[str, Outcome], live: Live, site: Path, now: datetime) -> Release:
    old_manifest = read_json(live, "v1/manifest.json")
    old_entries = (old_manifest or {}).get("datasets", {})
    state = read_json(live, "v1/state.json") or {}
    versions = read_json(live, "v1/versions.json") or {}
    release = Release()
    entries: dict[str, dict] = {}
    files: dict[str, bytes] = {}

    for name, outcome in outcomes.items():
        old = old_entries.get(name)
        if outcome.error:
            release.failed[name] = outcome.error
            state.setdefault(name, {})["lastError"] = {"at": iso(now), "message": outcome.error[:500]}
        envelope = outcome.envelope
        if envelope is not None and (old is None or old.get("contentHash") != content_hash(envelope)):
            version = (old or {}).get("version", 0) + 1
            envelope = {**envelope, "version": version}
            data = encode(envelope)
            path = f"data/{name}.v{version}.json"
            entries[name] = {"version": version, "schemaVersion": envelope["schemaVersion"], "path": path, "sha256": sha256(data),
                             "bytes": len(data), "records": len(envelope["records"]), "contentHash": content_hash(envelope),
                             "updatedAt": iso(now), "minAppVersion": DATASETS[name].min_app_version}
            files[path] = data
            versions[name] = (versions.get(name, []) + [version])[-KEEP_VERSIONS:]
            release.changed.append(name)
        elif old is not None:
            data = live(f"v1/{old['path']}")
            if data is None or sha256(data) != old["sha256"]:
                raise RuntimeError(f"The published {old['path']} is missing or does not match its sha256.")
            entries[name] = old
            files[old["path"]] = data
        else:
            continue  # never published and nothing valid now
        files[f"data/{name}.latest.json"] = files[entries[name]["path"]]
        for kept in versions.get(name, [])[:-1]:
            path = f"data/{name}.v{kept}.json"
            if path not in files and (older := live(f"v1/{path}")) is not None:
                files[path] = older
        versions[name] = [v for v in versions.get(name, []) if f"data/{name}.v{v}.json" in files]
        if outcome.checked and not outcome.error:
            state[name] = {"checkedAt": iso(now), "records": entries[name]["records"]}

    # Waiting for review: fresh for datasets read in this run, carried over for the others.
    old_items = (read_json(live, "v1/quarantine.json") or {}).get("items", [])
    checked = {name for name, o in outcomes.items() if o.checked and not o.error}
    items = [i for i in old_items if i["dataset"] not in checked] + [asdict(i) for name in checked for i in outcomes[name].held]
    items.sort(key=lambda i: (i["dataset"], i["id"]))
    quarantine_bytes = json.dumps({"items": items}, ensure_ascii=False, indent=1).encode() + b"\n"
    quarantine_entry = {"path": "quarantine.json", "count": len(items), "sha256": sha256(quarantine_bytes)}
    release.held = len(items)

    release_id = now.strftime("%Y-%m-%dT%H-%MZ")
    history = read_json(live, "v1/changelog/latest.json") or {"releases": []}
    for old_release in history["releases"]:
        if (notes := live(f"v1/{old_release['path']}")) is not None:
            files[old_release["path"]] = notes
    if release.changed or old_manifest is None or (old_manifest.get("quarantine") or {}).get("sha256") != quarantine_entry["sha256"]:
        applied = {name: ([{"op": "add", "key": "*", "old": None, "new": {"name": f"first release, {entries[name]['records']:,} records"}}]
                          if outcomes[name].first else outcomes[name].applied) for name in release.changed}
        notes_path = f"changelog/{release_id}.json"
        files[notes_path] = json.dumps(changelog.release_notes(applied, release_id, iso(now)), ensure_ascii=False, indent=1).encode() + b"\n"
        history["releases"] = ([{"releaseId": release_id, "publishedAt": iso(now), "path": notes_path, "summary": summary(release.changed, entries),
                                 "counts": changelog.counts(applied)}] + history["releases"])[:20]
        release.manifest = {
            "manifestVersion": MANIFEST_VERSION, "releaseId": release_id, "publishedAt": iso(now),
            "minAppVersion": MIN_APP_VERSION, "datasets": dict(sorted(entries.items())), "changelog": notes_path,
            "quarantine": quarantine_entry, "summary": summary(release.changed, entries)}
        manifest_bytes = json.dumps(release.manifest, ensure_ascii=False, indent=1).encode() + b"\n"
        key = signing.load()
        signature = signing.sign(manifest_bytes, key) if key else None
    else:
        # Nothing changed: the manifest keeps its bytes and its signature, and publishedAt stays the same.
        manifest_bytes = live("v1/manifest.json")
        release.manifest = old_manifest
        signature = live("v1/manifest.sig")
    release.signed = signature is not None
    for kept in history["releases"]:
        files.setdefault(kept["path"], live(f"v1/{kept['path']}") or b"")

    out = site / "v1"
    (out / "data").mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        (out / path).parent.mkdir(parents=True, exist_ok=True)
        (out / path).write_bytes(data)
    (out / "manifest.json").write_bytes(manifest_bytes)
    if signature:
        (out / "manifest.sig").write_bytes(signature)
    (out / "quarantine.json").write_bytes(quarantine_bytes)
    (out / "changelog").mkdir(exist_ok=True)
    (out / "changelog" / "latest.json").write_text(json.dumps(history, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "state.json").write_text(json.dumps(dict(sorted(state.items())), indent=1) + "\n")
    (out / "versions.json").write_text(json.dumps(dict(sorted(versions.items())), indent=1) + "\n")
    (site / ".nojekyll").write_bytes(b"")
    (site / "index.html").write_text(status_page(release.manifest, state), encoding="utf-8")
    (site / "LICENSES.html").write_text(licenses_html(), encoding="utf-8")
    return release


def summary(changed: list[str], entries: dict[str, dict]) -> dict:
    if not changed:
        return {"en": "First release", "nl": "Eerste versie"}
    names = ", ".join(f"{name} (v{entries[name]['version']})" for name in changed)
    return {"en": f"Updated: {names}", "nl": f"Bijgewerkt: {names}"}


def status_page(manifest: dict | None, state: dict) -> str:
    rows = ""
    for name, entry in ((manifest or {}).get("datasets") or {}).items():
        checked = state.get(name, {}).get("checkedAt", "–")
        error = state.get(name, {}).get("lastError")
        note = f'<span class="bad">last run failed: {html.escape(error["message"][:120])}</span>' if error else ""
        rows += (f"<tr><td><a href=\"v1/{entry['path']}\">{name}</a></td><td>v{entry['version']}</td><td>{entry['records']:,}</td>"
                 f"<td>{entry['updatedAt'][:10]}</td><td>{checked[:16].replace('T', ' ')}</td><td>{note}</td></tr>")
    released = (manifest or {}).get("publishedAt", "–")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PackWise data</title><style>body{{font:15px -apple-system,system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#222}}
table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:.4rem;border-bottom:1px solid #ddd}}.bad{{color:#b00}}a{{color:#0a66c2}}</style>
<h1>PackWise data</h1><p>Open travel data for the PackWise app, rebuilt from public sources. No personal data.
Release {html.escape(released)}. <a href="v1/manifest.json">manifest.json</a> · <a href="v1/changelog/latest.json">What changed</a> ·
<a href="v1/quarantine.json">Waiting for review: {((manifest or {}).get("quarantine") or {}).get("count", 0)}</a> · <a href="LICENSES.html">Sources and licences</a></p>
<table><tr><th>Dataset</th><th>Version</th><th>Records</th><th>Changed</th><th>Checked (UTC)</th><th></th></tr>{rows}</table></html>
"""


def licenses_markdown() -> str:
    lines = ["# Sources and licences", "", "Generated from `sources.yaml` by `python -m pipeline licenses`. Do not edit by hand.", "",
             "Derived datasets are published under the most restrictive licence of their inputs. Data from ODbL sources "
             "(Trainline stations, mledoze countries) is offered under the ODbL 1.0; this public repository is the share-alike copy.", ""]
    for source in sources().values():
        if source.get("see"):
            continue
        lines.append(f"- **{source['id']}** ({source.get('dataset', '')}): {source.get('url', '')} · licence: {source.get('license', 'see source')}")
    return "\n".join(lines) + "\n"


def licenses_html() -> str:
    items = "".join(f"<li><b>{html.escape(s['id'])}</b> ({html.escape(str(s.get('dataset', '')))}): "
                    f"<a href=\"{html.escape(str(s.get('url', '')))}\">{html.escape(str(s.get('url', '')))}</a> · {html.escape(str(s.get('license', 'see source')))}</li>"
                    for s in sources().values() if not s.get("see"))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>PackWise data · sources and licences</title>
<style>body{{font:15px -apple-system,system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem}}</style>
<h1>Sources and licences</h1><p>Derived data from ODbL sources is offered under the ODbL 1.0. Weather data from Apple is never part of this site.</p><ul>{items}</ul></html>
"""
