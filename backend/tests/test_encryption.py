from copy import deepcopy

import pytest

from app.crypto.encryption import EncryptionError, EncryptionKeyring
from app.domain.ledgers.verification import VerificationStatus
from app.api import _repository, current_user
from app.main import app
from fastapi.testclient import TestClient


def test_aes_gcm_encrypt_decrypt_wrong_key_and_authenticated_fields():
    first = EncryptionKeyring.generate("encryption-v1")
    second = EncryptionKeyring.generate("encryption-v2")
    payload = {"display_name": "Fictional Patient", "notes": "Synthetic clinical note"}
    context = {"patient_id": "PAT-9001", "document_id": "REC-9001-A", "version": 2,
               "content_type": "medical-record"}
    envelope = first.encrypt(payload, **context)
    assert envelope["algorithm"] == "AES-256-GCM"
    assert payload["display_name"] not in str(envelope)
    assert first.decrypt(envelope, **context) == payload
    with pytest.raises(EncryptionError):
        second.decrypt(envelope, **context)
    with pytest.raises(EncryptionError):
        first.decrypt(envelope, **{**context, "version": 1})
    altered = deepcopy(envelope)
    altered["ciphertext"] = ("A" if altered["ciphertext"][0] != "A" else "B") + altered["ciphertext"][1:]
    with pytest.raises(EncryptionError):
        first.decrypt(altered, **context)
    altered_tag = deepcopy(envelope)
    altered_tag["ciphertext"] = altered_tag["ciphertext"][:-1] + ("A" if altered_tag["ciphertext"][-1] != "A" else "B")
    with pytest.raises(EncryptionError):
        first.decrypt(altered_tag, **context)


def test_keyring_keeps_old_key_versions_for_decryption():
    old = EncryptionKeyring.generate("key-old")
    new = EncryptionKeyring.generate("key-new")
    rotated = EncryptionKeyring(active_key_id="key-new", keys={**old.keys, **new.keys})
    values = {"conditions": ["fictional"]}
    old_ciphertext = old.encrypt(values, patient_id="PAT-9002", document_id="PAT-9002", version=1,
                                 content_type="patient-profile")
    assert rotated.decrypt(old_ciphertext, patient_id="PAT-9002", document_id="PAT-9002", version=1,
                           content_type="patient-profile") == values


def test_mongo_persistence_encrypts_profile_and_record_and_verifies_commitment(mongo_repo):
    mongo_repo.register_patient("PAT-9003", {"display_name": "Fictional Aarav Mehta", "conditions": ["fictional"]})
    patient_doc = mongo_repo.patients.find_one({"patient_id": "PAT-9003"})
    assert "Fictional Aarav Mehta" not in str(patient_doc)
    assert patient_doc["encrypted_profile"]["algorithm"] == "AES-256-GCM"
    assert mongo_repo.get_patient("PAT-9003")["display_name"] == "Fictional Aarav Mehta"

    created = mongo_repo.create_medical_record({
        "patient_id": "PAT-9003", "record_id": "REC-9003-A", "record_type": "consultation",
        "occurred_at": "2026-01-01T09:00:00Z", "summary": "fictional record summary",
        "payload": {"notes": "private fictional note"}, "synthetic": True,
    }, idempotency_key="encrypted-record-9003")
    raw_record = mongo_repo.records.find_one({"record_id": "REC-9003-A"})
    assert "fictional record summary" not in str(raw_record)
    assert "private fictional note" not in str(raw_record)
    assert raw_record["encrypted_payload"]["algorithm"] == "AES-256-GCM"
    assert created["record"]["summary"] == "fictional record summary"
    mongo_repo.checkpoint_patient("PAT-9003")
    assert mongo_repo.verify_patient("PAT-9003").status == VerificationStatus.VALID


def test_profile_update_keeps_immutable_versions_and_signed_ledger_history(mongo_repo):
    mongo_repo.register_patient("PAT-9004", {"display_name": "Aarav Mehta"})
    updated = mongo_repo.update_patient_profile("PAT-9004", {"display_name": "Aarav Mehta Rao"}, actor_id="USR-DEMO")
    history = mongo_repo.list_patient_versions("PAT-9004")
    assert updated["display_name"] == "Aarav Mehta Rao"
    assert [item["version"] for item in history] == [1, 2]
    assert history[0]["profile"]["display_name"] == "Aarav Mehta"
    assert history[1]["profile"]["display_name"] == "Aarav Mehta Rao"
    assert len(mongo_repo.list_blocks("PAT-9004", "medical")) == 2
    assert len(mongo_repo.list_blocks("PAT-9004", "audit")) == 2
    assert mongo_repo.verify_patient("PAT-9004").status == VerificationStatus.VALID


def test_plaintext_migration_preserves_ledger_verification(mongo_repo):
    mongo_repo.register_patient("PAT-9005", {"display_name": "Mira Iyer"})
    mongo_repo.create_medical_record({
        "patient_id": "PAT-9005", "record_id": "REC-9005-A", "record_type": "consultation",
        "occurred_at": "2026-02-02T09:00:00Z", "summary": "fictional before migration",
        "payload": {"notes": "fictional note"}, "synthetic": True,
    }, idempotency_key="legacy-before-migration")
    mongo_repo.checkpoint_patient("PAT-9005")
    raw = mongo_repo.records.find_one({"record_id": "REC-9005-A"})
    plaintext = mongo_repo._record_plaintext(raw)
    mongo_repo.records.replace_one({"_id": raw["_id"]}, {"_id": raw["_id"], **plaintext})
    assert "fictional before migration" in str(mongo_repo.records.find_one({"record_id": "REC-9005-A"}))

    outcome = mongo_repo.migrate_plaintext_documents()
    migrated = mongo_repo.records.find_one({"record_id": "REC-9005-A"})
    assert outcome["records_migrated"] == 1
    assert outcome["failed"] == []
    assert "fictional before migration" not in str(migrated)
    assert mongo_repo.get_record("PAT-9005", "REC-9005-A")["summary"] == "fictional before migration"
    assert mongo_repo.verify_patient("PAT-9005").status == VerificationStatus.VALID


def test_decryption_failure_denies_read_and_audits_without_plaintext(mongo_repo):
    mongo_repo.register_patient("PAT-9006", {"display_name": "Kavya Rao"})
    mongo_repo.create_medical_record({
        "patient_id": "PAT-9006", "record_id": "REC-9006-A", "record_type": "consultation",
        "occurred_at": "2026-03-03T09:00:00Z", "summary": "secret fictional summary",
        "payload": {"notes": "secret fictional note"}, "synthetic": True,
    }, idempotency_key="decrypt-failure-9006")
    mongo_repo.checkpoint_patient("PAT-9006")
    stored = mongo_repo.records.find_one({"record_id": "REC-9006-A"})
    ciphertext = stored["encrypted_payload"]["ciphertext"]
    mongo_repo.records.update_one({"_id": stored["_id"]}, {
        "$set": {"encrypted_payload.ciphertext": ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]}
    })
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: {"user_id": "USR-DOCTOR", "role": "doctor"}
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/patients/PAT-9006/bundle")
        assert response.status_code == 503
        events = list(mongo_repo.security_events.find({"action": "DECRYPTION_FAILURE"}))
        assert events
        assert "secret fictional summary" not in str(events)
        assert "secret fictional note" not in str(events)
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)
