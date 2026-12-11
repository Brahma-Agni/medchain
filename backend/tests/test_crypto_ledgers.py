from datetime import datetime, timezone

import pytest

from app.crypto.canonical import canonical_json, record_hash
from app.crypto.keys import KeyRing, SigningKey
from app.domain.ledgers.blocks import GENESIS_PREVIOUS_HASH, build_block
from app.domain.ledgers.checkpoints import create_checkpoint
from app.domain.ledgers.verification import VerificationStatus, verify_ledgers


def genesis_pair(key: SigningKey):
    medical = build_block(
        signing_key=key,
        patient_id="PAT-TEST-01",
        ledger_type="medical",
        index=0,
        event_id="REG-TEST-01",
        event_type="PATIENT_REGISTERED",
        previous_hash=GENESIS_PREVIOUS_HASH,
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
    ).to_document()
    audit = build_block(
        signing_key=key,
        patient_id="PAT-TEST-01",
        ledger_type="audit",
        index=0,
        event_id="REG-TEST-01",
        event_type="PATIENT_REGISTERED",
        previous_hash=GENESIS_PREVIOUS_HASH,
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
    ).to_document()
    return medical, audit


def checkpoint(key, medical, audit):
    return create_checkpoint(
        patient_id="PAT-TEST-01",
        heads={
            "medical": {"index": medical["index"], "current_hash": medical["current_hash"]},
            "audit": {"index": audit["index"], "current_hash": audit["current_hash"]},
        },
        signing_key=key,
        checkpoint_id="checkpoint-test-01",
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )


def test_canonical_json_normalizes_unicode_and_utc_timestamps():
    value = {"z": "MédChain", "time": datetime(2026, 1, 1, tzinfo=timezone.utc), "a": 1}
    assert canonical_json(value) == b'{"a":1,"time":"2026-01-01T00:00:00.000Z","z":"M\xc3\xa9dChain"}'


def test_canonical_json_rejects_naive_timestamps_and_nonfinite_numbers():
    with pytest.raises(ValueError, match="timezone"):
        canonical_json({"time": datetime(2026, 1, 1)})
    with pytest.raises(ValueError, match="non-finite"):
        canonical_json({"value": float("nan")})


def test_genesis_blocks_share_registration_event_but_have_distinct_chains(signing_key):
    medical, audit = genesis_pair(signing_key)
    assert medical["index"] == audit["index"] == 0
    assert medical["event_id"] == audit["event_id"] == "REG-TEST-01"
    assert medical["ledger_type"] != audit["ledger_type"]
    assert medical["current_hash"] != audit["current_hash"]
    assert medical["previous_hash"] == GENESIS_PREVIOUS_HASH


def test_valid_chains_and_signed_checkpoint_verify(signing_key):
    medical, audit = genesis_pair(signing_key)
    ring = KeyRing({signing_key.key_id: signing_key.public_key_b64})
    result = verify_ledgers(
        patient_id="PAT-TEST-01",
        medical_blocks=[medical],
        audit_blocks=[audit],
        keyring=ring,
        checkpoint=checkpoint(signing_key, medical, audit),
    )
    assert result.status == VerificationStatus.VALID
    assert result.checked_blocks == 2


def test_altered_block_payload_is_detected(signing_key):
    medical, audit = genesis_pair(signing_key)
    medical["event_type"] = "CONSULTATION_CREATED"
    result = verify_ledgers(
        patient_id="PAT-TEST-01",
        medical_blocks=[medical],
        audit_blocks=[audit],
        keyring=KeyRing({signing_key.key_id: signing_key.public_key_b64}),
        checkpoint=checkpoint(signing_key, medical, audit),
    )
    assert result.status == VerificationStatus.INVALID
    assert any(issue.category in {"block_hash", "signature", "checkpoint_mismatch"} for issue in result.issues)


def test_broken_link_and_invalid_signature_are_detected(signing_key):
    medical, audit = genesis_pair(signing_key)
    second = build_block(
        signing_key=signing_key,
        patient_id="PAT-TEST-01",
        ledger_type="medical",
        index=1,
        event_id="EVT-02",
        event_type="CONSULTATION_CREATED",
        previous_hash="sha256:" + ("f" * 64),
    ).to_document()
    audit["signature"] = "invalid"
    result = verify_ledgers(
        patient_id="PAT-TEST-01",
        medical_blocks=[medical, second],
        audit_blocks=[audit],
        keyring=KeyRing({signing_key.key_id: signing_key.public_key_b64}),
        checkpoint=checkpoint(signing_key, second, audit),
    )
    assert result.status == VerificationStatus.INVALID
    assert {issue.category for issue in result.issues} >= {"previous_hash", "signature"}


def test_missing_checkpoint_is_incomplete(signing_key):
    medical, audit = genesis_pair(signing_key)
    result = verify_ledgers(
        patient_id="PAT-TEST-01",
        medical_blocks=[medical],
        audit_blocks=[audit],
        keyring=KeyRing({signing_key.key_id: signing_key.public_key_b64}),
    )
    assert result.status == VerificationStatus.INCOMPLETE
    assert any(issue.category == "missing_checkpoint" for issue in result.issues)


def test_record_mismatch_is_detected(signing_key):
    medical, audit = genesis_pair(signing_key)
    record = {"record_id": "REC-01", "patient_id": "PAT-TEST-01", "summary": "synthetic"}
    event = build_block(
        signing_key=signing_key,
        patient_id="PAT-TEST-01",
        ledger_type="medical",
        index=1,
        event_id="EVT-REC-01",
        event_type="MEDICAL_RECORD_CREATED",
        record_id="REC-01",
        record_hash=record_hash(record),
        previous_hash=medical["current_hash"],
    ).to_document()
    altered_record = {**record, "summary": "tampered"}
    result = verify_ledgers(
        patient_id="PAT-TEST-01",
        medical_blocks=[medical, event],
        audit_blocks=[audit],
        keyring=KeyRing({signing_key.key_id: signing_key.public_key_b64}),
        records={"REC-01": altered_record},
        checkpoint=checkpoint(signing_key, event, audit),
    )
    assert result.status == VerificationStatus.INVALID
    assert any(issue.category == "record_hash" for issue in result.issues)
