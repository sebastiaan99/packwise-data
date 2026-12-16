# Public keys

Only public keys live here. The private keys are GitHub secrets of the `production` environment and a copy in the owner's password manager.

| Key | Use | Public key (Ed25519, raw, base64) |
|---|---|---|
| Manifest signing, primary (16 December 2026) | `v1/manifest.sig` is this key's signature over the exact bytes of `v1/manifest.json` | `elNR2M2IafFsmDRpuj+RzV88zCIJKCKx0tVaN0eZbA0=` |

The app ships these public keys and refuses a manifest whose signature doesn't match any of them.
