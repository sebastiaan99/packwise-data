"""P3: policy and quarantine, release notes, signing and the CloudKit signal. No network."""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from pipeline import changelog, cloudkit_signal, signing
from pipeline.policy import apply, change_id

TODAY = date(2026, 12, 16)


def visa(country, status, days=90):
    return {"country": country, "status": status, "days": days}


# Policy

def test_a_visa_status_change_waits_but_days_do_not():
    old = [visa("ZA", "visa free"), visa("US", "eta", 90), visa("TR", "visa free")]
    new = [visa("ZA", "visa required", None), visa("US", "eta", 60), visa("TR", "visa free")]
    result = apply("visa_BE", "country", old, new, TODAY)
    assert [i.key for i in result.held] == ["ZA"] and "Foreign Affairs" in result.held[0].reason
    published = {r["country"]: r for r in result.records}
    assert published["ZA"]["status"] == "visa free" and published["US"]["days"] == 60
    assert [c["key"] for c in result.applied] == ["US"]


def test_unconfirmed_routes_wait_and_removed_ones_stay():
    route = lambda dest, confirmed=None: {"id": f"BRU-{dest}-SN", "origin": "BRU", "destination": dest, "confirmedBy": confirmed}  # noqa: E731
    old = [route("JNB"), route("LIS")]
    new = [route("JNB"), route("ZNZ"), route("FAO", {"sourceId": "airport-websites", "date": "2026-12-15"})]
    result = apply("routes", "id", old, new, TODAY)
    assert sorted(i.key for i in result.held) == ["BRU-LIS-SN", "BRU-ZNZ-SN"]
    assert sorted(r["destination"] for r in result.records) == ["FAO", "JNB", "LIS"]


def test_a_big_batch_waits_as_a_whole():
    old = [{"iata": f"A{i:02d}", "name": "x"} for i in range(100)]
    new = [{"iata": f"A{i:02d}", "name": "y" if i < 5 else "x"} for i in range(100)]
    result = apply("airports", "iata", old, new, TODAY)
    assert len(result.held) == 5 and all("whole batch" in i.reason for i in result.held)
    assert all(r["name"] == "x" for r in result.records)
    small = apply("airports", "iata", old, [*new[:1], *old[1:]], TODAY)
    assert not small.held and small.records[0]["name"] == "y"


def test_verified_flags_alone_are_not_a_big_change():
    country = lambda code, verified: {"iso2": code, "plugTypes": {"value": ["C"], "verified": verified}, "drivingSide": {"value": "right", "verified": verified}}  # noqa: E731
    old = [country(f"C{i}", False) for i in range(80)]
    new = [country(f"C{i}", True) for i in range(80)]
    result = apply("countries", "iso2", old, new, TODAY)
    assert not result.held and all(r["plugTypes"]["verified"] for r in result.records)


def test_approved_changes_are_applied_and_rejected_ones_never():
    old, new = [visa("ZA", "visa free")], [visa("ZA", "e-visa")]
    identifier = change_id("visa_BE", "ZA", new[0], "update")
    approved = apply("visa_BE", "country", old, new, TODAY, decided={"approve": {identifier}, "reject": set()})
    assert not approved.held and approved.records[0]["status"] == "e-visa"
    rejected = apply("visa_BE", "country", old, new, TODAY, decided={"approve": set(), "reject": {identifier}})
    assert not rejected.held and rejected.records[0]["status"] == "visa free"


def test_held_changes_expire_after_60_days():
    old, new = [visa("ZA", "visa free")], [visa("ZA", "e-visa")]
    first = apply("visa_BE", "country", old, new, TODAY)
    item = first.held[0]
    assert item.expiresAt == (TODAY + timedelta(days=60)).isoformat()
    later = apply("visa_BE", "country", old, new, TODAY + timedelta(days=30), known={item.id: item})
    assert later.held[0].firstSeen == TODAY.isoformat()
    expired = apply("visa_BE", "country", old, new, TODAY + timedelta(days=61), known={item.id: item})
    assert not expired.held and expired.records[0]["status"] == "visa free"


def test_price_jumps_wait():
    old = [{"country": "NL", "acMedianPerKwh": 0.45, "dcMedianPerKwh": 0.65, "hpcMedianPerKwh": 0.7, "homePerKwh": 0.3}]
    new = [{**old[0], "dcMedianPerKwh": 0.9}]
    assert apply("evCharging", "country", old, new, TODAY).held
    assert not apply("evCharging", "country", old, [{**old[0], "dcMedianPerKwh": 0.7}], TODAY).held


# Release notes

def test_release_notes_read_like_sentences():
    notes = changelog.release_notes({
        "airports": [{"op": "update", "key": "KBP", "old": {"iata": "KBP", "name": "Boryspil International Airport", "municipality": "Boryspil"},
                      "new": {"iata": "KBP", "name": "Boryspil International Airport", "municipality": "Kyiv"}}],
        "fx": [{"op": "add", "key": "ISK", "old": None, "new": {"currency": "ISK", "perEUR": 150.1}}],
        "visa_BE": [{"op": "remove", "key": "XX", "old": {"country": "XX", "status": "visa free", "days": None}, "new": None}]},
        "2026-12-16T04-17Z", "2026-12-16T04:17:00Z")
    kbp = notes["datasets"]["airports"][0]
    assert kbp["label"]["en"] == "Airport · KBP Boryspil International Airport" and kbp["old"] == "municipality: Boryspil" and kbp["new"] == "municipality: Kyiv"
    assert notes["datasets"]["fx"][0]["label"]["nl"] == "Wisselkoers · ISK" and notes["datasets"]["visa_BE"][0]["old"] == "XX"


# Signing

def test_the_manifest_signature_verifies_with_the_public_key(tmp_path):
    public = signing.generate(tmp_path / "key.pem")
    key = signing.load((tmp_path / "key.pem").read_text())
    data = b'{"manifestVersion":1}\n'
    signature = signing.sign(data, key)
    assert signing.verify(data, signature, public)
    assert not signing.verify(data + b" ", signature, public)
    assert oct((tmp_path / "key.pem").stat().st_mode & 0o777) == "0o600"
    assert signing.load("") is None


def test_published_manifests_are_signed_when_the_key_is_set(tmp_path, monkeypatch):
    from pipeline.tests.test_pipeline import go
    public = signing.generate(tmp_path / "key.pem")
    monkeypatch.setenv(signing.ENV, (tmp_path / "key.pem").read_text())
    release, _ = go(tmp_path, "site1")
    manifest = (tmp_path / "site1/v1/manifest.json").read_bytes()
    assert release.signed and signing.verify(manifest, (tmp_path / "site1/v1/manifest.sig").read_bytes(), public)
    assert json.loads((tmp_path / "site1/v1/changelog/latest.json").read_text())["releases"][0]["releaseId"] == json.loads(manifest)["releaseId"]
    # A run without changes keeps both the manifest and its signature.
    go(tmp_path, "site2", live="site1", now=datetime(2026, 12, 25, 5, tzinfo=timezone.utc), force=True)
    assert (tmp_path / "site2/v1/manifest.sig").read_bytes() == (tmp_path / "site1/v1/manifest.sig").read_bytes()
    assert (tmp_path / "site2/v1/manifest.json").read_bytes() == manifest


# CloudKit signal

def test_the_cloudkit_request_is_signed_as_apple_describes():
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    manifest = {"releaseId": "2026-12-16T04-17Z", "publishedAt": "2026-12-16T04:17:00Z", "summary": {"en": "Updated: fx (v3)", "nl": "Bijgewerkt: fx (v3)"},
                "datasets": {"fx": {}, "airports": {}}}
    payload = cloudkit_signal.body(manifest)
    fields = json.loads(payload)["operations"][0]["record"]["fields"]
    assert fields["publishedAt"]["value"] == 1797394620000 and fields["datasets"]["value"] == ["airports", "fx"]
    now = datetime(2026, 12, 16, 4, 20, tzinfo=timezone.utc)
    request = cloudkit_signal.signed_request("iCloud.be.sebastiaanheirbaut.packwise", "abc123", pem, payload, now)
    assert request.full_url == "https://api.apple-cloudkit.com/database/1/iCloud.be.sebastiaanheirbaut.packwise/production/public/records/modify"
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["x-apple-cloudkit-request-iso8601date"] == "2026-12-16T04:20:00Z"
    message = f"2026-12-16T04:20:00Z:{base64.b64encode(hashlib.sha256(payload).digest()).decode()}:/database/1/iCloud.be.sebastiaanheirbaut.packwise/production/public/records/modify"
    key.public_key().verify(base64.b64decode(headers["x-apple-cloudkit-request-signaturev1"]), message.encode(), ec.ECDSA(hashes.SHA256()))
    assert cloudkit_signal.send(manifest, now).startswith("skipped")


def test_signal_targets_are_one_per_line():
    text = "iCloud.be.sebastiaanheirbaut.packwise development abc123\niCloud.be.sebastiaanheirbaut.packwise.dev development def456\nnonsense\n"
    assert cloudkit_signal.targets(text) == [("iCloud.be.sebastiaanheirbaut.packwise", "development", "abc123"),
                                             ("iCloud.be.sebastiaanheirbaut.packwise.dev", "development", "def456")]


def test_a_cloudkit_key_pair_signs_requests(tmp_path):
    public = signing.generate_cloudkit(tmp_path / "ck.pem")
    assert public.startswith("-----BEGIN PUBLIC KEY-----")
    request = cloudkit_signal.signed_request("iCloud.x", "id", (tmp_path / "ck.pem").read_text(), b"{}", datetime(2026, 12, 16, tzinfo=timezone.utc), "development")
    assert "/development/public/records/modify" in request.full_url
