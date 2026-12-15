"""After a deploy: one DataRelease record in the public CloudKit database, so iPhones hear about the release within minutes.

CloudKit Web Services with a server-to-server key (ECDSA P-256). Secrets, only in the GitHub environment "production":
- PW_CLOUDKIT_KEY: the private key (PEM). The same public key can be registered in several containers.
- PW_CLOUDKIT_TARGETS: one line per container: `<container> <environment> <key id>`, for example
  `iCloud.be.sebastiaanheirbaut.packwise development 0123abcd…`. Apps run from Xcode use the development environment,
  App Store and TestFlight builds production; PackWise Dev has its own container.
If this fails the release still counts: the app's daily background check finds it anyway.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.request
from datetime import datetime

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .core import BASE_URL, USER_AGENT, iso

HOST = "https://api.apple-cloudkit.com"


def body(manifest: dict) -> bytes:
    published = datetime.fromisoformat(manifest["publishedAt"].replace("Z", "+00:00"))
    fields = {
        "releaseId": {"value": manifest["releaseId"]},
        "publishedAt": {"value": int(published.timestamp() * 1000)},
        "summaryEn": {"value": manifest["summary"]["en"]},
        "summaryNl": {"value": manifest["summary"]["nl"]},
        "datasets": {"value": sorted(manifest["datasets"])},
        "manifestURL": {"value": BASE_URL + "v1/manifest.json"},
    }
    return json.dumps({"operations": [{"operationType": "create", "record": {"recordType": "DataRelease", "fields": fields}}]},
                      separators=(",", ":")).encode()


def signed_request(container: str, key_id: str, private_pem: str, payload: bytes, now: datetime,
                   environment: str = "production") -> urllib.request.Request:
    subpath = f"/database/1/{container}/{environment}/public/records/modify"
    date = iso(now)
    digest = base64.b64encode(hashlib.sha256(payload).digest()).decode()
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("PW_CLOUDKIT_KEY is not an ECDSA key")
    signature = base64.b64encode(key.sign(f"{date}:{digest}:{subpath}".encode(), ec.ECDSA(hashes.SHA256()))).decode()
    return urllib.request.Request(HOST + subpath, data=payload, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": USER_AGENT,
        "X-Apple-CloudKit-Request-KeyID": key_id, "X-Apple-CloudKit-Request-ISO8601Date": date,
        "X-Apple-CloudKit-Request-SignatureV1": signature})


def targets(text: str) -> list[tuple[str, str, str]]:
    found = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in ("development", "production"):
            found.append((parts[0], parts[1], parts[2]))
    return found


def send(manifest: dict, now: datetime) -> str:
    key, places = os.environ.get("PW_CLOUDKIT_KEY", ""), targets(os.environ.get("PW_CLOUDKIT_TARGETS", ""))
    if not (key.strip() and places):
        return "skipped: the CloudKit secrets are not set yet"
    done, problems = [], []
    for container, environment, key_id in places:
        try:
            request = signed_request(container, key_id, key, body(manifest), now, environment)
            with urllib.request.urlopen(request, timeout=30) as response:
                answer = json.loads(response.read())
            errors = [r for r in answer.get("records", []) if "serverErrorCode" in r]
            if errors:
                raise RuntimeError(errors[0])
            done.append(f"{container} ({environment})")
        except Exception as error:
            detail = error.read().decode("utf-8", "replace")[:300] if hasattr(error, "read") else str(error)
            problems.append(f"{container} ({environment}): {detail}")
    if problems:
        raise RuntimeError("; ".join(problems) + (f" (sent to {', '.join(done)})" if done else ""))
    return f"DataRelease {manifest['releaseId']} created in {', '.join(done)}"
