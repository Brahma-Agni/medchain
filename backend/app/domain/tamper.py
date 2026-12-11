"""Reversible, explicitly demo-only mutation of a seeded synthetic record."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from pymongo.errors import DuplicateKeyError

from app.domain.security import audit_patient_action
from app.repositories.mongo_ledger import MongoLedgerRepository


class TamperConflict(ValueError):
    pass


def tamper_demo_record(repository: MongoLedgerRepository, *, patient_id: str, record_id: str, actor_id: str) -> bool:
    record = repository.records.find_one(
        {"patient_id": patient_id, "record_id": record_id, "synthetic": True}
    )
    if not record:
        raise LookupError("Seeded synthetic record not found")
    try:
        repository.demo_tamper_backups.insert_one(deepcopy(record))
    except DuplicateKeyError:
        raise TamperConflict("A demo record is already altered; restore it first") from None
    envelope = record.get("encrypted_payload") or {}
    ciphertext = envelope.get("ciphertext")
    if not ciphertext:
        repository.demo_tamper_backups.delete_one({"_id": record["_id"]})
        raise LookupError("Seeded encrypted synthetic record not found")
    mutated = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
    result = repository.records.update_one(
        {"_id": record["_id"], "synthetic": True},
        {"$set": {"encrypted_payload.ciphertext": mutated}},
    )
    if result.modified_count != 1:
        repository.demo_tamper_backups.delete_one({"_id": record["_id"]})
        raise LookupError("Seeded synthetic record not found")
    audit_patient_action(
        repository, patient_id=patient_id, event_type="DEMO_TAMPER_APPLIED", actor_id=actor_id
    )
    return True


def restore_demo_record(
    repository: MongoLedgerRepository, *, patient_id: str, record_id: str, actor_id: str
) -> bool:
    original = repository.demo_tamper_backups.find_one(
        {"patient_id": patient_id, "record_id": record_id, "synthetic": True}
    )
    if not original:
        return False
    repository.records.replace_one({"_id": original["_id"]}, original)
    repository.demo_tamper_backups.delete_one({"_id": original["_id"]})
    audit_patient_action(
        repository, patient_id=patient_id, event_type="DEMO_TAMPER_RESTORED", actor_id=actor_id
    )
    return True
