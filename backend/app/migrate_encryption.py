"""Inspect or reversibly encrypt legacy plaintext synthetic documents in MongoDB."""

from __future__ import annotations

import argparse
import json
from pymongo import MongoClient

from app.core.config import (
    CHECKPOINT_DIR,
    MEDCHAIN_ENCRYPTION_KEY_ID,
    MEDCHAIN_ENCRYPTION_KEYS_JSON,
    MEDCHAIN_SIGNING_KEY_ID,
    MEDCHAIN_SIGNING_PRIVATE_KEY_B64,
    MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON,
    MONGODB_DB_NAME,
    MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    MONGODB_URL,
)
from app.crypto.encryption import EncryptionKeyring
from app.crypto.keys import SigningKey, load_keyring
from app.repositories.mongo_ledger import MongoLedgerRepository


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Encrypt plaintext documents in place")
    args = parser.parse_args()
    if not MEDCHAIN_SIGNING_PRIVATE_KEY_B64:
        parser.error("MEDCHAIN_SIGNING_PRIVATE_KEY_B64 is not configured")
    try:
        signing_key = SigningKey.from_base64(MEDCHAIN_SIGNING_KEY_ID, MEDCHAIN_SIGNING_PRIVATE_KEY_B64)
        keyring = load_keyring(MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON)
        encryption = EncryptionKeyring.from_json(MEDCHAIN_ENCRYPTION_KEY_ID, MEDCHAIN_ENCRYPTION_KEYS_JSON)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    client = MongoClient(MONGODB_URL, serverSelectionTimeoutMS=MONGODB_SERVER_SELECTION_TIMEOUT_MS, tz_aware=True)
    try:
        client.admin.command("ping")
        repository = MongoLedgerRepository(
            client=client, database_name=MONGODB_DB_NAME, signing_key=signing_key,
            keyring=keyring, encryption_keyring=encryption, checkpoint_dir=CHECKPOINT_DIR,
        )
        pending = {
            "patients": repository.patients.count_documents(
                {"synthetic": True, "encrypted_profile": {"$exists": False}}
            ),
            "records": repository.records.count_documents(
                {"synthetic": True, "encrypted_payload": {"$exists": False}}
            ),
        }
        if not args.apply:
            print(json.dumps({"mode": "dry-run", "plaintext_documents": pending}, indent=2))
            return
        result = repository.migrate_plaintext_documents()
        verification = {
            patient["patient_id"]: repository.verify_patient(patient["patient_id"]).status.value
            for patient in repository.patients.find({"synthetic": True}, {"patient_id": 1, "_id": 0})
        }
        print(json.dumps({"mode": "applied", "before": pending, "result": result,
                          "ledger_verification": verification}, indent=2, default=str))
        if result["failed"] or any(status != "VALID" for status in verification.values()):
            raise SystemExit(2)
    finally:
        client.close()


if __name__ == "__main__":
    main()
