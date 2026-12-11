"""Ed25519 key handling; private key bytes are never stored in MongoDB."""

from __future__ import annotations

import base64
import binascii
import json
import os
from dataclasses import dataclass
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from app.crypto.canonical import canonical_json


@dataclass(frozen=True)
class SigningKey:
    key_id: str
    _private_key: Ed25519PrivateKey

    @classmethod
    def generate(cls, key_id: str) -> "SigningKey":
        return cls(key_id=key_id, _private_key=Ed25519PrivateKey.generate())

    @classmethod
    def from_base64(cls, key_id: str, encoded: str) -> "SigningKey":
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("signing key must be valid base64") from None
        if len(raw) != 32:
            raise ValueError("Ed25519 private key must decode to exactly 32 bytes")
        return cls(key_id=key_id, _private_key=Ed25519PrivateKey.from_private_bytes(raw))

    @property
    def private_key_b64(self) -> str:
        raw = self._private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        return base64.b64encode(raw).decode("ascii")

    @property
    def public_key_b64(self) -> str:
        raw = self._private_key.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
        return base64.b64encode(raw).decode("ascii")

    def sign(self, payload: object) -> str:
        signature = self._private_key.sign(payload if isinstance(payload, bytes) else canonical_json(payload))
        return base64.b64encode(signature).decode("ascii")


class KeyRing:
    """Trusted public keys indexed by stable key ID, supporting rotation."""

    def __init__(self, public_keys: Mapping[str, str] | None = None) -> None:
        self._keys: dict[str, Ed25519PublicKey] = {}
        for key_id, encoded in (public_keys or {}).items():
            self.add_base64(key_id, encoded)

    def add_base64(self, key_id: str, encoded: str) -> None:
        if not key_id:
            raise ValueError("key_id is required")
        try:
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) != 32:
                raise ValueError
            key = Ed25519PublicKey.from_public_bytes(raw)
        except (binascii.Error, ValueError):
            raise ValueError("Ed25519 public key must be valid base64 for 32 bytes") from None
        existing = self._keys.get(key_id)
        if existing is not None and existing.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        ) != raw:
            raise ValueError("key_id is already mapped to a different public key")
        self._keys[key_id] = key

    def verify(self, key_id: str, signature_b64: str, payload: object) -> bool | None:
        key = self._keys.get(key_id)
        if key is None:
            return None
        try:
            signature = base64.b64decode(signature_b64, validate=True)
            key.verify(signature, payload if isinstance(payload, bytes) else canonical_json(payload))
        except (binascii.Error, InvalidSignature, ValueError):
            return False
        return True

    def contains(self, key_id: str) -> bool:
        return key_id in self._keys


def load_signing_key(key_id: str | None = None, encoded: str | None = None) -> SigningKey:
    key_id = key_id or os.getenv("MEDCHAIN_SIGNING_KEY_ID", "medchain-demo-key-01")
    encoded = encoded if encoded is not None else os.getenv("MEDCHAIN_SIGNING_PRIVATE_KEY_B64", "")
    if not encoded:
        raise RuntimeError("MEDCHAIN_SIGNING_PRIVATE_KEY_B64 is not configured")
    return SigningKey.from_base64(key_id, encoded)


def load_keyring(encoded: str | None = None) -> KeyRing:
    encoded = encoded if encoded is not None else os.getenv("MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON", "{}")
    try:
        public_keys = json.loads(encoded)
    except json.JSONDecodeError:
        raise ValueError("MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON must be a JSON object") from None
    if not isinstance(public_keys, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in public_keys.items()):
        raise ValueError("MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON must map key IDs to base64 public keys")
    return KeyRing(public_keys)
