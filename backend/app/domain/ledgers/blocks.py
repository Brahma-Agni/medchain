"""Block construction and chain-specific signing payloads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Mapping
from uuid import uuid4

from app.crypto.canonical import canonical_json, sha256, utcnow
from app.crypto.keys import SigningKey

LedgerType = Literal["medical", "audit"]
GENESIS_PREVIOUS_HASH = "sha256:" + ("0" * 64)


@dataclass(frozen=True)
class LedgerBlock:
    block_id: str
    patient_id: str
    ledger_type: LedgerType
    index: int
    event_id: str
    event_type: str
    record_id: str | None
    record_hash: str | None
    timestamp: datetime
    previous_hash: str
    current_hash: str
    signature: str
    key_id: str

    def hash_payload(self) -> dict[str, Any]:
        return {
            "block_id": self.block_id,
            "patient_id": self.patient_id,
            "ledger_type": self.ledger_type,
            "index": self.index,
            "event_id": self.event_id,
            "event_type": self.event_type,
            "record_id": self.record_id,
            "record_hash": self.record_hash,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "key_id": self.key_id,
        }

    def signing_payload(self) -> dict[str, Any]:
        return {
            "current_hash": self.current_hash,
            "patient_id": self.patient_id,
            "ledger_type": self.ledger_type,
            "index": self.index,
            "key_id": self.key_id,
        }

    def to_document(self) -> dict[str, Any]:
        result = self.hash_payload()
        result.update(current_hash=self.current_hash, signature=self.signature)
        return result

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> "LedgerBlock":
        values = {key: value for key, value in document.items() if key != "_id"}
        return cls(**values)


def build_block(
    *,
    signing_key: SigningKey,
    patient_id: str,
    ledger_type: LedgerType,
    index: int,
    event_id: str,
    event_type: str,
    previous_hash: str,
    record_id: str | None = None,
    record_hash: str | None = None,
    timestamp: datetime | None = None,
    block_id: str | None = None,
) -> LedgerBlock:
    if ledger_type not in {"medical", "audit"}:
        raise ValueError("ledger_type must be medical or audit")
    if index < 0:
        raise ValueError("block index cannot be negative")
    block = LedgerBlock(
        block_id=block_id or str(uuid4()),
        patient_id=patient_id,
        ledger_type=ledger_type,
        index=index,
        event_id=event_id,
        event_type=event_type,
        record_id=record_id,
        record_hash=record_hash,
        timestamp=timestamp or utcnow(),
        previous_hash=previous_hash,
        current_hash="",
        signature="",
        key_id=signing_key.key_id,
    )
    current_hash = sha256(canonical_json(block.hash_payload()))
    unsigned = LedgerBlock(**{**block.__dict__, "current_hash": current_hash})
    signature = signing_key.sign(unsigned.signing_payload())
    return LedgerBlock(**{**unsigned.__dict__, "signature": signature})
