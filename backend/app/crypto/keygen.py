"""Print one local demo signing keypair for a protected ignored `.env` file."""

import base64
import json
import secrets
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--encryption":
        encryption_key = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
        key_id = "medchain-local-01"
        print(f"MEDCHAIN_ENCRYPTION_KEY_ID={key_id}")
        print("MEDCHAIN_ENCRYPTION_KEYS_JSON=" + json.dumps({key_id: encryption_key}))
        return
    private_key = secrets.token_bytes(32)
    public_key = Ed25519PrivateKey.from_private_bytes(private_key).public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    key_id = "medchain-demo-key-01"
    print(f"MEDCHAIN_SIGNING_KEY_ID={key_id}")
    print("MEDCHAIN_SIGNING_PRIVATE_KEY_B64=" + base64.b64encode(private_key).decode("ascii"))
    print("MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON=" + json.dumps({key_id: base64.b64encode(public_key).decode("ascii")}))


if __name__ == "__main__":
    main()
