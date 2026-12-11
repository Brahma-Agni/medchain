from concurrent.futures import ThreadPoolExecutor
import os

import pytest

from app.domain.ledgers.verification import VerificationStatus
from app.repositories.mongo_ledger import IdempotencyConflict


def test_registration_creates_distinct_shared_event_genesis_and_external_checkpoint(mongo_repo):
    created = mongo_repo.register_patient("PAT-TEST-10", {"display_name": "Synthetic Demo"})
    medical = mongo_repo.list_blocks("PAT-TEST-10", "medical")
    audit = mongo_repo.list_blocks("PAT-TEST-10", "audit")

    assert created["patient"]["synthetic"] is True
    assert len(medical) == len(audit) == 1
    assert medical[0]["index"] == audit[0]["index"] == 0
    assert medical[0]["event_id"] == audit[0]["event_id"]
    assert medical[0]["current_hash"] != audit[0]["current_hash"]
    assert not ({"summary", "payload", "display_name"} & set(medical[0]))
    checkpoint = mongo_repo.load_external_checkpoint("PAT-TEST-10")
    assert checkpoint is not None
    assert mongo_repo.verify_patient("PAT-TEST-10").status == VerificationStatus.VALID


def test_record_write_is_atomic_idempotent_and_hashes_stored_content(mongo_repo):
    mongo_repo.register_patient("PAT-TEST-11")
    record = {
        "patient_id": "PAT-TEST-11",
        "record_id": "REC-TEST-11",
        "record_type": "consultation",
        "occurred_at": "2026-01-15T09:30:00Z",
        "summary": "Synthetic demonstration consultation",
        "payload": {"reason": "fictional routine follow-up"},
    }
    first = mongo_repo.create_medical_record(record, idempotency_key="create-11")
    second = mongo_repo.create_medical_record(record, idempotency_key="create-11")
    assert first == second
    mongo_repo.checkpoint_patient("PAT-TEST-11")
    assert len(mongo_repo.list_blocks("PAT-TEST-11", "medical")) == 2
    assert len(mongo_repo.list_blocks("PAT-TEST-11", "audit")) == 2
    assert mongo_repo.verify_patient("PAT-TEST-11").status == VerificationStatus.VALID
    medical_block = first["medical_block"]
    assert "summary" not in medical_block and "payload" not in medical_block


def test_idempotency_key_rejects_a_different_request(mongo_repo):
    mongo_repo.register_patient("PAT-TEST-12")
    mongo_repo.append_event(
        patient_id="PAT-TEST-12",
        ledger_type="medical",
        event_type="CONSULTATION_CREATED",
        idempotency_key="operation-12",
    )
    with pytest.raises(IdempotencyConflict):
        mongo_repo.append_event(
            patient_id="PAT-TEST-12",
            ledger_type="medical",
            event_type="PRESCRIPTION_CREATED",
            idempotency_key="operation-12",
        )
    assert len(mongo_repo.list_blocks("PAT-TEST-12", "medical")) == 2


def test_concurrent_appends_keep_one_valid_contiguous_chain(mongo_repo):
    mongo_repo.register_patient("PAT-TEST-13")

    def append(number: int):
        return mongo_repo.append_event(
            patient_id="PAT-TEST-13",
            ledger_type="medical",
            event_type="CONSULTATION_CREATED",
            idempotency_key=f"parallel-{number}",
        )

    with ThreadPoolExecutor(max_workers=12) as executor:
        blocks = list(executor.map(append, range(24)))

    chain = mongo_repo.list_blocks("PAT-TEST-13", "medical")
    assert len(blocks) == 24
    assert [block["index"] for block in chain] == list(range(25))
    assert len({block["current_hash"] for block in chain}) == 25
    mongo_repo.checkpoint_patient("PAT-TEST-13")
    assert mongo_repo.verify_patient("PAT-TEST-13").status == VerificationStatus.VALID


def test_transaction_rolls_back_record_if_audit_append_fails(mongo_repo, monkeypatch):
    mongo_repo.register_patient("PAT-TEST-14")
    original_append = mongo_repo._append_in_transaction

    def fail_audit(session, **kwargs):
        if kwargs["ledger_type"] == "audit":
            raise RuntimeError("simulated audit append failure")
        return original_append(session, **kwargs)

    monkeypatch.setattr(mongo_repo, "_append_in_transaction", fail_audit)
    with pytest.raises(RuntimeError, match="simulated audit append failure"):
        mongo_repo.create_medical_record(
            {"patient_id": "PAT-TEST-14", "record_id": "REC-ROLLBACK", "summary": "synthetic"},
            idempotency_key="rollback-14",
        )
    assert not mongo_repo.list_records("PAT-TEST-14")
    assert len(mongo_repo.list_blocks("PAT-TEST-14", "medical")) == 1
    assert len(mongo_repo.list_blocks("PAT-TEST-14", "audit")) == 1


def test_missing_external_checkpoint_is_incomplete(mongo_repo):
    mongo_repo.register_patient("PAT-TEST-16")
    checkpoint_file = mongo_repo.checkpoints.find_one({"patient_id": "PAT-TEST-16"})["export_path"]
    from pathlib import Path

    Path(checkpoint_file).unlink()
    result = mongo_repo.verify_patient("PAT-TEST-16")
    assert result.status == VerificationStatus.INCOMPLETE
    assert any(issue.category == "missing_checkpoint" for issue in result.issues)


def test_records_and_chains_survive_new_client_connection(mongo_repo, signing_key, keyring, encryption_keyring):
    from pymongo import MongoClient

    mongo_repo.register_patient("PAT-TEST-15")
    mongo_repo.append_event(
        patient_id="PAT-TEST-15",
        ledger_type="medical",
        event_type="LAB_REPORT_ADDED",
        idempotency_key="lab-15",
    )
    mongo_repo.checkpoint_patient("PAT-TEST-15")
    new_client = MongoClient(
        os.environ.get("MONGODB_URL", "mongodb://mongo:27017/?replicaSet=rs0"),
        serverSelectionTimeoutMS=5000,
        tz_aware=True,
    )
    try:
        reopened = type(mongo_repo)(
            client=new_client,
            database_name=mongo_repo.db.name,
            signing_key=signing_key,
            keyring=keyring,
            encryption_keyring=encryption_keyring,
            checkpoint_dir=mongo_repo.checkpoint_dir,
        )
        assert len(reopened.list_blocks("PAT-TEST-15", "medical")) == 2
        assert reopened.verify_patient("PAT-TEST-15").status == VerificationStatus.VALID
    finally:
        new_client.close()
