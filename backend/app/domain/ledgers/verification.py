"""Chain, signature, record-hash, and external-checkpoint verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping, Sequence

from app.crypto.canonical import canonical_json, record_hash, sha256
from app.crypto.keys import KeyRing
from app.domain.ledgers.blocks import GENESIS_PREVIOUS_HASH, LedgerBlock
from app.domain.ledgers.checkpoints import Checkpoint, verify_checkpoint


class VerificationStatus(str, Enum):
    VALID = "VALID"
    INVALID = "INVALID"
    INCOMPLETE = "INCOMPLETE"
    NOT_CHECKED = "NOT_CHECKED"


@dataclass(frozen=True)
class VerificationIssue:
    category: str
    message: str
    ledger_type: str | None = None
    index: int | None = None


@dataclass
class VerificationResult:
    status: VerificationStatus = VerificationStatus.NOT_CHECKED
    checked_blocks: int = 0
    checked_records: int = 0
    issues: list[VerificationIssue] = field(default_factory=list)

    def add_invalid(self, category: str, message: str, ledger_type: str | None = None, index: int | None = None) -> None:
        self.issues.append(VerificationIssue(category, message, ledger_type, index))

    def add_incomplete(self, category: str, message: str, ledger_type: str | None = None, index: int | None = None) -> None:
        self.issues.append(VerificationIssue(category, message, ledger_type, index))


def _verify_chain(
    *,
    patient_id: str,
    ledger_type: str,
    documents: Sequence[Mapping[str, Any]],
    keyring: KeyRing,
    records: Mapping[str, Mapping[str, Any]],
    record_commitment: Callable[[Mapping[str, Any], str], str] | None = None,
    result: VerificationResult,
) -> tuple[int, str] | None:
    if not documents:
        result.add_incomplete("missing_ledger", "Ledger has no genesis block", ledger_type)
        return None

    previous_hash = GENESIS_PREVIOUS_HASH
    for expected_index, document in enumerate(documents):
        try:
            block = LedgerBlock.from_document(document)
        except (KeyError, TypeError, ValueError):
            result.add_invalid("block_schema", "Block fields are invalid", ledger_type, expected_index)
            continue

        result.checked_blocks += 1
        if block.patient_id != patient_id or block.ledger_type != ledger_type:
            result.add_invalid("chain_identity", "Block belongs to another chain", ledger_type, expected_index)
        if block.index != expected_index:
            result.add_invalid("sequence", "Block index is not contiguous", ledger_type, expected_index)
        if block.previous_hash != previous_hash:
            result.add_invalid("previous_hash", "Previous-hash link does not match", ledger_type, expected_index)

        calculated_hash = sha256(canonical_json(block.hash_payload()))
        if block.current_hash != calculated_hash:
            result.add_invalid("block_hash", "Block hash does not match its payload", ledger_type, expected_index)

        signature_state = keyring.verify(block.key_id, block.signature, block.signing_payload())
        if signature_state is None:
            result.add_incomplete("missing_key", "Trusted public key is unavailable", ledger_type, expected_index)
        elif not signature_state:
            result.add_invalid("signature", "Block signature is invalid", ledger_type, expected_index)

        if block.record_id is not None:
            record = records.get(block.record_id)
            if record is None:
                result.add_incomplete("missing_record", "Referenced record is unavailable", ledger_type, expected_index)
            elif block.record_hash is None:
                result.add_invalid("record_hash_missing", "Referenced record has no block hash", ledger_type, expected_index)
            else:
                result.checked_records += 1
                try:
                    calculated_record_hash = (
                        record_commitment(record, block.record_hash)
                        if record_commitment is not None
                        else record_hash(record)
                    )
                except (KeyError, TypeError, ValueError):
                    result.add_invalid("record_decryption", "Referenced encrypted record could not be authenticated", ledger_type, expected_index)
                    previous_hash = block.current_hash
                    continue
                if calculated_record_hash != block.record_hash:
                    result.add_invalid("record_hash", "Referenced record hash does not match", ledger_type, expected_index)
        previous_hash = block.current_hash

    return documents[-1].get("index"), documents[-1].get("current_hash")


def verify_ledgers(
    *,
    patient_id: str,
    medical_blocks: Sequence[Mapping[str, Any]],
    audit_blocks: Sequence[Mapping[str, Any]],
    keyring: KeyRing,
    records: Mapping[str, Mapping[str, Any]] | None = None,
    record_commitment: Callable[[Mapping[str, Any], str], str] | None = None,
    checkpoint: Checkpoint | None = None,
) -> VerificationResult:
    """Verify both chains and compare them to one trusted external checkpoint."""
    result = VerificationResult()
    records = records or {}
    medical_head = _verify_chain(
        patient_id=patient_id,
        ledger_type="medical",
        documents=medical_blocks,
        keyring=keyring,
        records=records,
        record_commitment=record_commitment,
        result=result,
    )
    audit_head = _verify_chain(
        patient_id=patient_id,
        ledger_type="audit",
        documents=audit_blocks,
        keyring=keyring,
        records=records,
        record_commitment=record_commitment,
        result=result,
    )

    if medical_blocks and audit_blocks:
        try:
            medical_genesis = LedgerBlock.from_document(medical_blocks[0])
            audit_genesis = LedgerBlock.from_document(audit_blocks[0])
            if (
                medical_genesis.index != 0
                or audit_genesis.index != 0
                or medical_genesis.event_type != "PATIENT_REGISTERED"
                or audit_genesis.event_type != "PATIENT_REGISTERED"
                or medical_genesis.event_id != audit_genesis.event_id
            ):
                result.add_invalid("genesis_relationship", "Ledger genesis blocks do not share the registration event")
        except (KeyError, TypeError, ValueError):
            result.add_invalid("genesis_relationship", "Ledger genesis blocks are invalid")

    if checkpoint is None:
        result.add_incomplete("missing_checkpoint", "External checkpoint was not supplied")
    else:
        checkpoint_state = verify_checkpoint(checkpoint, keyring)
        if checkpoint_state is None:
            result.add_incomplete("missing_checkpoint_key", "Checkpoint signing key is unavailable")
        elif not checkpoint_state:
            result.add_invalid("checkpoint_signature", "Checkpoint signature is invalid")
        if checkpoint.patient_id != patient_id:
            result.add_invalid("checkpoint_patient", "Checkpoint belongs to another patient")
        expected_heads = {"medical": medical_head, "audit": audit_head}
        for ledger_type, head in expected_heads.items():
            stored = checkpoint.heads.get(ledger_type)
            if stored is None:
                result.add_incomplete("checkpoint_head_missing", "Checkpoint is missing a ledger head", ledger_type)
            elif head is not None and (stored.get("index"), stored.get("current_hash")) != head:
                result.add_invalid("checkpoint_mismatch", "Ledger head differs from external checkpoint", ledger_type)

    if any(issue.category in {"missing_ledger", "missing_key", "missing_record", "missing_checkpoint", "missing_checkpoint_key", "checkpoint_head_missing"} for issue in result.issues):
        result.status = VerificationStatus.INCOMPLETE
    if any(issue.category not in {"missing_ledger", "missing_key", "missing_record", "missing_checkpoint", "missing_checkpoint_key", "checkpoint_head_missing"} for issue in result.issues):
        result.status = VerificationStatus.INVALID
    if not result.issues:
        result.status = VerificationStatus.VALID
    return result
