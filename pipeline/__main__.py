"""python -m pipeline run [--force] [--only fx,airports] [--live URL-or-folder] [--site site]
python -m pipeline licenses        (writes LICENSES.md from sources.yaml)"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .core import BASE_URL, SITE, Context, now_utc
from .publish import licenses_markdown
from .run import live_site, report_markdown, run


def main() -> int:
    parser = argparse.ArgumentParser(prog="pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run", help="ingest what is due and write site/")
    go.add_argument("--force", action="store_true", help="read every source, whatever its cadence")
    go.add_argument("--only", default="", help="comma-separated datasets")
    go.add_argument("--live", default=BASE_URL, help="the published site (URL or folder)")
    go.add_argument("--site", default=str(SITE))
    commands.add_parser("licenses", help="write LICENSES.md")
    args = parser.parse_args()

    if args.command == "licenses":
        Path("LICENSES.md").write_text(licenses_markdown(), encoding="utf-8")
        return 0
    only = {name.strip() for name in args.only.split(",") if name.strip()} or None
    release, outcomes = run(Context(), live_site(args.live), Path(args.site), now_utc(), force=args.force, only=only)
    report = report_markdown(release, outcomes)
    print(report)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(summary).open("a").write("## Data pipeline run\n\n" + report)
    if output := os.environ.get("GITHUB_OUTPUT"):
        Path(output).open("a").write(f"failed={'true' if release.failed else 'false'}\nchanged={','.join(release.changed)}\n")
    # The site is written even when a dataset failed: the others still get published, the failure opens an issue.
    return 1 if release.failed else 0


if __name__ == "__main__":
    sys.exit(main())
