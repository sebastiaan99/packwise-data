"""python -m pipeline run [--force] [--only fx,airports] [--live URL-or-folder] [--site site]
python -m pipeline licenses        (writes LICENSES.md from sources.yaml)
python -m pipeline keys generate --out FILE   (new signing key; prints the public key for the app)
python -m pipeline keys cloudkit --out FILE   (new CloudKit server-to-server key; prints the public key for the CloudKit Console)
python -m pipeline signal --site site         (after a deploy: DataRelease record in CloudKit)"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .core import BASE_URL, SITE, Context, download, now_utc
from .cloudkit_signal import send
from .publish import licenses_markdown
from .signing import generate, generate_cloudkit
from .run import live_site, report_markdown, run


def main() -> int:
    parser = argparse.ArgumentParser(prog="pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run", help="ingest what is due and write site/")
    go.add_argument("--force", action="store_true", help="read every source, whatever its cadence")
    go.add_argument("--only", default="", help="comma-separated datasets")
    go.add_argument("--live", default=BASE_URL, help="the published site (URL or folder)")
    go.add_argument("--site", default=str(SITE))
    go.add_argument("--budget-minutes", type=float, default=45, help="climate and sea stop in time to finish within this")
    commands.add_parser("licenses", help="write LICENSES.md")
    keys = commands.add_parser("keys", help="signing keys")
    keys.add_argument("action", choices=["generate", "cloudkit"])
    keys.add_argument("--out", required=True, help="where to write the private key (keep it out of this repository)")
    signal = commands.add_parser("signal", help="create the CloudKit DataRelease record for the published manifest")
    signal.add_argument("--site", default=str(SITE))
    args = parser.parse_args()

    if args.command == "keys":
        out = Path(args.out).expanduser().resolve()
        if Path.cwd().resolve() in out.parents:
            parser.error("write the private key outside this repository, for example to your Desktop")
        if args.action == "cloudkit":
            public = generate_cloudkit(out)
            print(f"Private key written to {out} (only you can read it).")
            print("Public key for the CloudKit Console (copy all lines):")
            print(public)
            return 0
        public = generate(out)
        print(f"Private key written to {out} (only you can read it).")
        print(f"Public key for the app: {public}")
        return 0
    if args.command == "signal":
        import json
        local = Path(args.site) / "v1" / "manifest.json"
        manifest = json.loads(local.read_text() if local.exists() else download(BASE_URL + "v1/manifest.json"))
        try:
            print(send(manifest, now_utc()))
        except Exception as error:  # the release is out anyway; the app's daily check will find it
            print(f"::warning::CloudKit signal failed: {error}")
        return 0

    if args.command == "licenses":
        Path("LICENSES.md").write_text(licenses_markdown(), encoding="utf-8")
        return 0
    only = {name.strip() for name in args.only.split(",") if name.strip()} or None
    import time
    context = Context(deadline=time.monotonic() + args.budget_minutes * 60)
    release, outcomes = run(context, live_site(args.live), Path(args.site), now_utc(), force=args.force, only=only)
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
