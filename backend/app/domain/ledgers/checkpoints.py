"""Signed ledger-head manifests and protected external checkpoint exports."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from app.crypto.canonical import canonical_json, utcnow
from app.crypto.keys import KeyRing, SigningKey


@dataclass(frozen=True)
class Checkpoint:
    checkpoint_id: str
    version: int
    patient_id: str
    created_at: datetime
    key_id: str
    heads: dict[str, dict[str, Any]]
    signature: str

    def unsigned_manifest(self) -> dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "version": self.version,
            "patient_id": self.patient_id,
            "created_at": self.created_at,
            "key_id": self.key_id,
            "heads": self.heads,
        }

    def to_document(self) -> dict[str, Any]:
        return {**self.unsigned_manifest(), "signature": self.signature}

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> "Checkpoint":
        data = dict(document)
        created_at = data["created_at"]
        if isinstance(created_at, str):
            parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            data["created_at"] = parsed
        return cls(**data)


def create_checkpoint(
    *,
    patient_id: str,
    heads: Mapping[str, Mapping[str, Any]],
    signing_key: SigningKey,
    checkpoint_id: str | None = None,
    created_at: datetime | None = None,
) -> Checkpoint:
    manifest = Checkpoint(
        checkpoint_id=checkpoint_id or str(uuid4()),
        version=1,
        patient_id=patient_id,
        created_at=created_at or utcnow(),
        key_id=signing_key.key_id,
        heads={name: dict(value) for name, value in heads.items()},
        signature="",
    )
    return Checkpoint(**{**manifest.__dict__, "signature": signing_key.sign(manifest.unsigned_manifest())})


def verify_checkpoint(checkpoint: Checkpoint, keyring: KeyRing) -> bool | None:
    return keyring.verify(checkpoint.key_id, checkpoint.signature, checkpoint.unsigned_manifest())


def export_checkpoint(checkpoint: Checkpoint, directory: str | Path) -> Path:
    """Atomically write a mode-0600 JSON checkpoint outside the MongoDB volume."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", checkpoint.patient_id):
        raise ValueError("patient_id is not safe for a checkpoint path")
    target_dir = Path(directory) / checkpoint.patient_id
    target_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target_dir, 0o700)
    target = target_dir / f"{checkpoint.checkpoint_id}.json"
    file_descriptor, temporary_name = tempfile.mkstemp(prefix=".checkpoint-", dir=target_dir)
    try:
        os.fchmod(file_descriptor, 0o600)
        with os.fdopen(file_descriptor, "wb") as file:
            file.write(canonical_json(checkpoint.to_document()))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_name, target)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return target


def load_checkpoint(path: str | Path) -> Checkpoint:
    with Path(path).open("rb") as file:
        document = json.load(file)
    return Checkpoint.from_document(document)
