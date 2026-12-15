"""Ed25519 signature of manifest.json, so the app only accepts data that really comes from this pipeline.

The private key lives only in the GitHub secret PW_SIGNING_KEY (environment "production"); the public key is built into
the app, next to a backup public key whose private key the owner keeps offline (for key rotation).

    uv run python -m pipeline keys generate --out ~/Desktop/packwise-signing-key.pem
    gh secret set PW_SIGNING_KEY --env production < ~/Desktop/packwise-signing-key.pem
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ENV = "PW_SIGNING_KEY"


def generate(out: Path) -> str:
    """Writes a new private key (PEM, readable only by you) and returns the public key, base64 of its 32 raw bytes."""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    out = out.expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.touch(mode=0o600, exist_ok=False)
    out.write_bytes(pem)
    return public_base64(key)


def public_base64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def load(text: str | None = None) -> Ed25519PrivateKey | None:
    text = text if text is not None else os.environ.get(ENV, "")
    if not text.strip():
        return None
    key = serialization.load_pem_private_key(text.encode(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError(f"{ENV} is not an Ed25519 key")
    return key


def sign(data: bytes, key: Ed25519PrivateKey) -> bytes:
    """Base64 of the signature over the exact bytes, as the app expects in manifest.sig."""
    return base64.b64encode(key.sign(data)) + b"\n"


def verify(data: bytes, signature: bytes, public: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public)).verify(base64.b64decode(signature.strip()), data)
        return True
    except Exception:
        return False


def generate_cloudkit(out: Path) -> str:
    """A CloudKit server-to-server key (ECDSA P-256): the private key goes to `out`, the public key (PEM) is returned
    to paste into the CloudKit Console under Tokens & Keys → Server-to-Server Keys."""
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    out = out.expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.touch(mode=0o600, exist_ok=False)
    out.write_bytes(pem)
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
