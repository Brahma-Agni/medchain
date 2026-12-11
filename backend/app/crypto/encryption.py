"""Application-level AES-256-GCM encryption for synthetic patient documents."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from typing import Any, Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.crypto.canonical import canonical_json


class EncryptionError(ValueError):
    """Raised when encrypted content cannot be safely authenticated or decoded."""


@dataclass(frozen=True)
class EncryptionKeyring:
    """Active write key plus retained key versions for decrypting older documents."""

    active_key_id: str
    keys: Mapping[str, bytes]

    @classmethod
    def from_json(cls, active_key_id: str, encoded: str) -> "EncryptionKeyring":
        try:
            values = json.loads(encoded)
        except json.JSONDecodeError:
            raise ValueError("MEDCHAIN_ENCRYPTION_KEYS_JSON must be a JSON object") from None
        if not isinstance(values, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in values.items()):
            raise ValueError("MEDCHAIN_ENCRYPTION_KEYS_JSON must map key IDs to base64 keys")
        keys: dict[str, bytes] = {}
        for key_id, value in values.items():
            try:
                raw = base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("Encryption keys must be valid base64") from None
            if len(raw) != 32:
                raise ValueError("AES-256 keys must decode to exactly 32 bytes")
            keys[key_id] = raw
        if not active_key_id or active_key_id not in keys:
            raise ValueError("Active encryption key ID must exist in MEDCHAIN_ENCRYPTION_KEYS_JSON")
        return cls(active_key_id=active_key_id, keys=keys)

    @classmethod
    def generate(cls, key_id: str = "medchain-local-01") -> "EncryptionKeyring":
        return cls(active_key_id=key_id, keys={key_id: secrets.token_bytes(32)})

    def _aad(self, *, patient_id: str, document_id: str, version: int, content_type: str) -> bytes:
        return canonical_json({
            "patient_id": patient_id,
            "document_id": document_id,
            "version": version,
            "content_type": content_type,
        })

    def encrypt(
        self,
        value: Mapping[str, Any],
        *,
        patient_id: str,
        document_id: str,
        version: int,
        content_type: str,
    ) -> dict[str, str]:
        key = self.keys[self.active_key_id]
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(key).encrypt(
            nonce,
            canonical_json(value),
            self._aad(patient_id=patient_id, document_id=document_id, version=version, content_type=content_type),
        )
        return {
            "algorithm": "AES-256-GCM",
            "key_id": self.active_key_id,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }

    def decrypt(
        self,
        envelope: Mapping[str, Any],
        *,
        patient_id: str,
        document_id: str,
        version: int,
        content_type: str,
    ) -> dict[str, Any]:
        key_id = envelope.get("key_id")
        key = self.keys.get(str(key_id))
        if envelope.get("algorithm") != "AES-256-GCM" or key is None:
            raise EncryptionError("Encrypted document key or algorithm is unavailable")
        try:
            nonce = base64.b64decode(str(envelope["nonce"]), validate=True)
            ciphertext = base64.b64decode(str(envelope["ciphertext"]), validate=True)
            if len(nonce) != 12:
                raise ValueError
            plaintext = AESGCM(key).decrypt(
                nonce,
                ciphertext,
                self._aad(patient_id=patient_id, document_id=document_id, version=version, content_type=content_type),
            )
            value = json.loads(plaintext)
        except (KeyError, ValueError, binascii.Error, InvalidTag, json.JSONDecodeError, UnicodeDecodeError):
            raise EncryptionError("Encrypted document authentication failed") from None
        if not isinstance(value, dict):
            raise EncryptionError("Encrypted document payload is invalid")
        return value

    def commitment(self, value: Mapping[str, Any], key_id: str | None = None) -> str:
        """Create a privacy-preserving keyed commitment for content referenced by a ledger."""
        selected_id = key_id or self.active_key_id
        key = self.keys.get(selected_id)
        if key is None:
            raise EncryptionError("Commitment key is unavailable")
        domain_key = hmac.new(key, b"medchain-record-commitment-v1", hashlib.sha256).digest()
        digest = hmac.new(domain_key, canonical_json(value), hashlib.sha256).hexdigest()
        return f"hmac-sha256:{selected_id}:{digest}"

    def key_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.keys))
