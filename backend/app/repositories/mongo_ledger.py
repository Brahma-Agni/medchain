"""Transactional MongoDB storage for records and patient-scoped ledgers."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping
from uuid import uuid4

from pymongo import ASCENDING, MongoClient

from app.crypto.canonical import canonical_json, record_hash, utcnow
from app.crypto.encryption import EncryptionError, EncryptionKeyring
from app.crypto.keys import KeyRing, SigningKey
from app.domain.ledgers.blocks import GENESIS_PREVIOUS_HASH, LedgerBlock, LedgerType, build_block
from app.domain.ledgers.checkpoints import Checkpoint, create_checkpoint, export_checkpoint, load_checkpoint
from app.domain.ledgers.verification import VerificationResult, verify_ledgers

PATIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class PatientNotFound(LookupError):
    pass


class PatientAlreadyExists(ValueError):
    pass


class IdempotencyConflict(ValueError):
    pass


class CheckpointExportError(RuntimeError):
    pass


class MongoLedgerRepository:
    """Persist block chains with Mongo transactions and a compare-and-swap head."""

    def __init__(
        self,
        *,
        client: MongoClient,
        database_name: str,
        signing_key: SigningKey,
        keyring: KeyRing,
        encryption_keyring: EncryptionKeyring,
        checkpoint_dir: str | Path,
    ) -> None:
        self.client = client
        self.db = client[database_name]
        self.signing_key = signing_key
        self.keyring = keyring
        self.encryption_keyring = encryption_keyring
        self.keyring.add_base64(signing_key.key_id, signing_key.public_key_b64)
        self.checkpoint_dir = Path(checkpoint_dir)
        self.patients = self.db["patients"]
        self.patient_versions = self.db["patient_versions"]
        self.doctors = self.db["doctors"]
        self.organizations = self.db["organizations"]
        self.records = self.db["medical_records"]
        self.medical_blocks = self.db["medical_blocks"]
        self.audit_blocks = self.db["audit_blocks"]
        self.heads = self.db["ledger_heads"]
        self.idempotency = self.db["idempotency_records"]
        self.checkpoints = self.db["integrity_checkpoints"]
        self.legacy_imports = self.db["legacy_imports"]
        self.patient_import_jobs = self.db["patient_import_jobs"]
        self.users = self.db["users"]
        self.user_sessions = self.db["user_sessions"]
        self.access_tokens = self.db["access_tokens"]
        self.security_events = self.db["security_events"]
        self.rate_limits = self.db["rate_limits"]
        self.demo_tamper_backups = self.db["demo_tamper_backups"]
        self.ensure_indexes()

    def ensure_indexes(self) -> None:
        self.patients.create_index([("patient_id", ASCENDING)], unique=True)
        self.patient_versions.create_index([("patient_id", ASCENDING), ("version", ASCENDING)], unique=True)
        self.doctors.create_index([("doctor_id", ASCENDING)], unique=True)
        self.organizations.create_index([("organization_id", ASCENDING)], unique=True)
        self.records.create_index([("patient_id", ASCENDING), ("record_id", ASCENDING)], unique=True)
        self.records.create_index([("patient_id", ASCENDING), ("occurred_at", ASCENDING)])
        self.records.create_index(
            [("patient_id", ASCENDING), ("supersedes_record_id", ASCENDING)],
            unique=True,
            partialFilterExpression={"supersedes_record_id": {"$type": "string"}},
        )
        for collection in (self.medical_blocks, self.audit_blocks):
            collection.create_index([("block_id", ASCENDING)], unique=True)
            collection.create_index([("patient_id", ASCENDING), ("index", ASCENDING)], unique=True)
            collection.create_index([("patient_id", ASCENDING), ("event_id", ASCENDING)], unique=True)
        self.heads.create_index([("patient_id", ASCENDING), ("ledger_type", ASCENDING)], unique=True)
        self.idempotency.create_index([("patient_id", ASCENDING), ("operation", ASCENDING), ("key_hash", ASCENDING)], unique=True)
        self.checkpoints.create_index([("patient_id", ASCENDING), ("created_at", ASCENDING)])
        self.checkpoints.create_index([("checkpoint_id", ASCENDING)], unique=True)
        self.legacy_imports.create_index([("import_id", ASCENDING)], unique=True)
        self.patient_import_jobs.create_index([("idempotency_key", ASCENDING)], unique=True)
        self.users.create_index([("username", ASCENDING)], unique=True)
        self.user_sessions.create_index([("token_hash", ASCENDING)], unique=True)
        self._ensure_expiry_lookup_index(self.user_sessions)
        self.access_tokens.create_index([("token_hash", ASCENDING)], unique=True)
        self._ensure_expiry_lookup_index(self.access_tokens)
        self.security_events.create_index([("created_at", ASCENDING)])
        self.demo_tamper_backups.create_index(
            [("patient_id", ASCENDING), ("record_id", ASCENDING)], unique=True
        )
        self._ensure_expiry_lookup_index(self.rate_limits)

    @staticmethod
    def _ensure_expiry_lookup_index(collection: Any) -> None:
        """Migrate old TTL indexes to lookups; app code validates and cleans expiry."""
        existing = collection.index_information().get("expires_at_1")
        if existing and "expireAfterSeconds" in existing:
            collection.drop_index("expires_at_1")
        collection.create_index([("expires_at", ASCENDING)])

    @staticmethod
    def _validate_patient_id(patient_id: str) -> None:
        if not PATIENT_ID_PATTERN.fullmatch(patient_id):
            raise ValueError("patient_id must be 1-64 URL-safe characters")

    @staticmethod
    def _collection_name(ledger_type: LedgerType) -> str:
        return f"{ledger_type}_blocks"

    def _blocks(self, ledger_type: LedgerType):
        return self.medical_blocks if ledger_type == "medical" else self.audit_blocks

    @staticmethod
    def _idempotency_identity(patient_id: str, operation: str, idempotency_key: str) -> str:
        raw = f"{patient_id}\0{operation}\0{idempotency_key}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _fingerprint(value: Mapping[str, Any]) -> str:
        return hashlib.sha256(canonical_json(value)).hexdigest()

    def _run_transaction(self, operation: Callable[[Any], Any]) -> Any:
        with self.client.start_session() as session:
            return session.with_transaction(operation)

    def _insert_genesis(
        self, session: Any, patient_id: str, ledger_type: LedgerType, event_id: str, profile_commitment: str
    ) -> dict[str, Any]:
        block = build_block(
            signing_key=self.signing_key,
            patient_id=patient_id,
            ledger_type=ledger_type,
            index=0,
            event_id=event_id,
            event_type="PATIENT_REGISTERED",
            previous_hash=GENESIS_PREVIOUS_HASH,
            record_hash=profile_commitment,
        ).to_document()
        self._blocks(ledger_type).insert_one(dict(block), session=session)
        self.heads.insert_one(
            {
                "patient_id": patient_id,
                "ledger_type": ledger_type,
                "index": 0,
                "current_hash": block["current_hash"],
            },
            session=session,
        )
        return block

    def register_patient(
        self, patient_id: str, profile: Mapping[str, Any] | None = None, *, allow_existing: bool = True
    ) -> dict[str, Any]:
        """Create synthetic patient identity and both shared-event genesis blocks."""
        self._validate_patient_id(patient_id)
        profile_document = dict(profile or {})
        if profile_document.get("patient_id", patient_id) != patient_id:
            raise ValueError("profile patient_id must match the registration patient_id")
        profile_document["patient_id"] = patient_id
        profile_document["synthetic"] = True
        profile_document["profile_version"] = 1
        event_id = f"REG-{uuid4()}"

        def operation(session: Any) -> dict[str, Any]:
            existing = self.patients.find_one({"patient_id": patient_id}, session=session)
            if existing:
                if not allow_existing:
                    raise PatientAlreadyExists("patient_id already exists")
                return {"patient": self._decode_patient(existing)}
            profile_document["created_at"] = utcnow()
            encrypted_profile = self.encryption_keyring.encrypt(
                profile_document,
                patient_id=patient_id,
                document_id=patient_id,
                version=1,
                content_type="patient-profile",
            )
            stored = {
                "patient_id": patient_id,
                "synthetic": True,
                "created_at": profile_document["created_at"],
                "profile_version": 1,
                "encrypted_profile": encrypted_profile,
            }
            self.patients.insert_one(dict(stored), session=session)
            self.patient_versions.insert_one(
                {"patient_id": patient_id, "version": 1, "created_at": profile_document["created_at"],
                 "actor_id": "system", "encrypted_profile": encrypted_profile},
                session=session,
            )
            commitment = self.encryption_keyring.commitment(profile_document)
            medical = self._insert_genesis(session, patient_id, "medical", event_id, commitment)
            audit = self._insert_genesis(session, patient_id, "audit", event_id, commitment)
            return {"patient": self._decode_patient(stored), "medical_genesis": medical, "audit_genesis": audit}

        try:
            result = self._run_transaction(operation)
        except PatientAlreadyExists:
            raise
        except Exception:
            if not allow_existing:
                if self.patients.find_one({"patient_id": patient_id}):
                    raise PatientAlreadyExists("patient_id already exists") from None
                raise
            # A concurrent idempotent registration may win the unique patient index.
            if not self.patients.find_one({"patient_id": patient_id}):
                raise
            result = {"patient": self._decode_patient(self.patients.find_one({"patient_id": patient_id}))}
        self.checkpoint_patient(patient_id)
        return result

    def _decode_patient(self, document: Mapping[str, Any]) -> dict[str, Any]:
        stored = {key: value for key, value in document.items() if key != "_id"}
        envelope = stored.get("encrypted_profile")
        if envelope is None:
            return stored
        version = int(stored.get("profile_version", 1))
        profile = self.encryption_keyring.decrypt(
            envelope,
            patient_id=str(stored["patient_id"]),
            document_id=str(stored["patient_id"]),
            version=version,
            content_type="patient-profile",
        )
        return {**profile, "patient_id": stored["patient_id"], "synthetic": stored.get("synthetic", True),
                "created_at": stored.get("created_at"), "profile_version": version}

    def update_patient_profile(
        self, patient_id: str, changes: Mapping[str, Any], *, actor_id: str
    ) -> dict[str, Any]:
        current = self.get_patient(patient_id)
        if current is None:
            raise PatientNotFound("patient does not exist")
        version = int(current.get("profile_version", 1)) + 1
        profile = {**current, **dict(changes), "patient_id": patient_id, "synthetic": True,
                   "profile_version": version, "modified_at": utcnow()}
        updated_at = utcnow()
        envelope = self.encryption_keyring.encrypt(
            profile, patient_id=patient_id, document_id=patient_id, version=version, content_type="patient-profile"
        )
        commitment = self.encryption_keyring.commitment(profile)
        event_id = f"PATIENT-{uuid4()}"

        def operation(session: Any) -> None:
            result = self.patients.update_one(
                {"patient_id": patient_id, "$or": [
                    {"profile_version": version - 1}, {"profile_version": {"$exists": False}}
                ]},
                {"$set": {"profile_version": version, "encrypted_profile": envelope}},
                session=session,
            )
            if result.modified_count != 1:
                raise RuntimeError("Patient profile changed during update; reload and retry")
            self.patient_versions.insert_one(
                {"patient_id": patient_id, "version": version, "created_at": updated_at,
                 "actor_id": actor_id, "encrypted_profile": envelope,
                 "supersedes_version": version - 1},
                session=session,
            )
            for ledger_type in ("medical", "audit"):
                self._append_in_transaction(
                    session,
                    patient_id=patient_id,
                    ledger_type=ledger_type,
                    event_id=event_id,
                    event_type="PATIENT_UPDATED",
                    content_hash=commitment,
                    timestamp=updated_at,
                )

        self._run_transaction(operation)
        self.checkpoint_patient(patient_id)
        return self.get_patient(patient_id) or {}

    def _append_in_transaction(
        self,
        session: Any,
        *,
        patient_id: str,
        ledger_type: LedgerType,
        event_id: str,
        event_type: str,
        record_id: str | None = None,
        content_hash: str | None = None,
        timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        head = self.heads.find_one(
            {"patient_id": patient_id, "ledger_type": ledger_type}, session=session
        )
        if head is None:
            raise PatientNotFound("patient ledger has not been registered")
        block = build_block(
            signing_key=self.signing_key,
            patient_id=patient_id,
            ledger_type=ledger_type,
            index=head["index"] + 1,
            event_id=event_id,
            event_type=event_type,
            record_id=record_id,
            record_hash=content_hash,
            timestamp=timestamp or utcnow(),
            previous_hash=head["current_hash"],
        ).to_document()
        result = self.heads.update_one(
            {
                "patient_id": patient_id,
                "ledger_type": ledger_type,
                "index": head["index"],
                "current_hash": head["current_hash"],
            },
            {"$set": {"index": block["index"], "current_hash": block["current_hash"]}},
            session=session,
        )
        if result.modified_count != 1:
            raise RuntimeError("ledger head changed during append; transaction must retry")
        self._blocks(ledger_type).insert_one(dict(block), session=session)
        return block

    def append_event(
        self,
        *,
        patient_id: str,
        ledger_type: LedgerType,
        event_type: str,
        event_id: str | None = None,
        record_id: str | None = None,
        content_hash: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self._validate_patient_id(patient_id)
        if not event_type or len(event_type) > 80:
            raise ValueError("event_type is required and must be at most 80 characters")
        caller_event_id = event_id
        event_id = event_id or str(uuid4())
        operation_name = f"append:{ledger_type}"
        payload = {
            "patient_id": patient_id,
            "ledger_type": ledger_type,
            "event_type": event_type,
            "record_id": record_id,
            "record_hash": content_hash,
        }
        if caller_event_id is not None:
            payload["event_id"] = caller_event_id
        fingerprint = self._fingerprint(payload)
        idem_id = self._idempotency_identity(patient_id, operation_name, idempotency_key) if idempotency_key else None

        def operation(session: Any) -> dict[str, Any]:
            if idem_id:
                previous = self.idempotency.find_one({"_id": idem_id}, session=session)
                if previous:
                    if previous["fingerprint"] != fingerprint:
                        raise IdempotencyConflict("idempotency key was already used for a different append")
                    block = self._blocks(ledger_type).find_one({"block_id": previous["block_id"]}, session=session)
                    return {key: value for key, value in block.items() if key != "_id"}
            block = self._append_in_transaction(
                session,
                patient_id=patient_id,
                ledger_type=ledger_type,
                event_id=event_id,
                event_type=event_type,
                record_id=record_id,
                content_hash=content_hash,
            )
            if idem_id:
                self.idempotency.insert_one(
                    {
                        "_id": idem_id,
                        "patient_id": patient_id,
                        "operation": operation_name,
                        "key_hash": idem_id,
                        "fingerprint": fingerprint,
                        "block_id": block["block_id"],
                        "created_at": utcnow(),
                    },
                    session=session,
                )
            return block

        return self._run_transaction(operation)

    def create_medical_record(
        self,
        record: Mapping[str, Any],
        *,
        idempotency_key: str,
        medical_event_type: str | None = None,
        audit_event_type: str = "RECORD_CREATED",
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically save a record and append its medical and audit events."""
        document = {key: value for key, value in record.items() if key != "_id"}
        patient_id = document.get("patient_id")
        record_id = document.get("record_id")
        if not isinstance(patient_id, str) or not isinstance(record_id, str) or not record_id:
            raise ValueError("record requires patient_id and record_id")
        self._validate_patient_id(patient_id)
        fingerprint = self.encryption_keyring.commitment(document)
        operation_name = "create_medical_record"
        idem_id = self._idempotency_identity(patient_id, operation_name, idempotency_key)
        event_id = f"RECORD-{uuid4()}"
        created_at = utcnow()
        stored_document = {**document, "created_at": created_at}
        version = int(stored_document.get("version", 1))
        envelope = self.encryption_keyring.encrypt(
            stored_document,
            patient_id=patient_id,
            document_id=record_id,
            version=version,
            content_type="medical-record",
        )
        stored = {
            "patient_id": patient_id,
            "record_id": record_id,
            "record_type": document.get("record_type", "unknown"),
            "occurred_at": document.get("occurred_at"),
            "version": version,
            "supersedes_record_id": document.get("supersedes_record_id"),
            "synthetic": bool(document.get("synthetic", True)),
            "created_at": created_at,
            "encrypted_payload": envelope,
        }
        content_hash = self.encryption_keyring.commitment(stored_document)

        def operation(session: Any) -> dict[str, Any]:
            previous = self.idempotency.find_one({"_id": idem_id}, session=session)
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise IdempotencyConflict("idempotency key was already used for a different record")
                stored_record = self.records.find_one(
                    {"patient_id": patient_id, "record_id": record_id}, session=session
                )
                medical = self.medical_blocks.find_one({"block_id": previous["medical_block_id"]}, session=session)
                audit = self.audit_blocks.find_one({"block_id": previous["audit_block_id"]}, session=session)
                return {
                    "record": self._decode_record(stored_record),
                    "medical_block": {key: value for key, value in medical.items() if key != "_id"},
                    "audit_block": {key: value for key, value in audit.items() if key != "_id"},
                }

            if not self.patients.find_one({"patient_id": patient_id}, session=session):
                raise PatientNotFound("patient ledger has not been registered")
            self.records.insert_one(dict(stored), session=session)
            medical = self._append_in_transaction(
                session,
                patient_id=patient_id,
                ledger_type="medical",
                event_id=event_id,
                event_type=medical_event_type or {
                    "consultation": "CONSULTATION_CREATED",
                    "diagnosis": "DIAGNOSIS_ADDED",
                    "lab": "LAB_REPORT_ADDED",
                    "lab_report": "LAB_REPORT_ADDED",
                    "prescription": "PRESCRIPTION_CREATED",
                }.get(str(document.get("record_type", "")).lower(), "MEDICAL_RECORD_CREATED"),
                record_id=record_id,
                content_hash=content_hash,
                timestamp=created_at,
            )
            audit = self._append_in_transaction(
                session,
                patient_id=patient_id,
                ledger_type="audit",
                event_id=f"AUDIT-{actor_id}-{uuid4()}" if actor_id else f"AUDIT-{uuid4()}",
                event_type=audit_event_type,
                record_id=record_id,
                content_hash=content_hash,
                timestamp=created_at,
            )
            self.idempotency.insert_one(
                {
                    "_id": idem_id,
                    "patient_id": patient_id,
                    "operation": operation_name,
                    "key_hash": idem_id,
                    "fingerprint": fingerprint,
                    "medical_block_id": medical["block_id"],
                    "audit_block_id": audit["block_id"],
                    "record_id": record_id,
                    "created_at": created_at,
                },
                session=session,
            )
            return {"record": self._decode_record(stored), "medical_block": medical, "audit_block": audit}

        return self._run_transaction(operation)

    def list_blocks(self, patient_id: str, ledger_type: LedgerType) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in block.items() if key != "_id"}
            for block in self._blocks(ledger_type).find({"patient_id": patient_id}).sort("index", ASCENDING)
        ]

    def list_records(self, patient_id: str) -> dict[str, dict[str, Any]]:
        return {
            record["record_id"]: {key: value for key, value in record.items() if key != "_id"}
            for record in self.records.find({"patient_id": patient_id})
        }

    @staticmethod
    def _without_mongo_id(document: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if document is None:
            return None
        return {key: value for key, value in document.items() if key != "_id"}

    def list_patients(self, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        cursor = self.patients.find({"synthetic": True}).sort("patient_id", ASCENDING).skip(offset).limit(limit)
        public_fields = {"patient_id", "display_name", "organization_id", "status", "synthetic"}
        return [
            {key: value for key, value in self._decode_patient(patient).items() if key in public_fields}
            for patient in cursor
        ]

    def get_patient(self, patient_id: str) -> dict[str, Any] | None:
        document = self.patients.find_one({"patient_id": patient_id, "synthetic": True})
        return self._decode_patient(document) if document else None

    def list_patient_versions(self, patient_id: str) -> list[dict[str, Any]]:
        versions = self.patient_versions.find({"patient_id": patient_id}).sort("version", ASCENDING)
        result = []
        for version_doc in versions:
            version = int(version_doc["version"])
            profile = self.encryption_keyring.decrypt(
                version_doc["encrypted_profile"], patient_id=patient_id, document_id=patient_id,
                version=version, content_type="patient-profile",
            ) if version_doc.get("encrypted_profile") else {}
            result.append({"patient_id": patient_id, "version": version,
                           "created_at": version_doc.get("created_at"), "actor_id": version_doc.get("actor_id"),
                           "supersedes_version": version_doc.get("supersedes_version"), "profile": profile})
        return result

    def _decode_record(self, document: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if document is None:
            return None
        stored = {key: value for key, value in document.items() if key != "_id"}
        envelope = stored.get("encrypted_payload")
        if envelope is None:
            return stored
        plaintext = self._record_plaintext(stored)
        return plaintext

    def _record_plaintext(self, document: Mapping[str, Any]) -> dict[str, Any]:
        envelope = document.get("encrypted_payload")
        if envelope is None:
            return {key: value for key, value in document.items() if key != "_id"}
        return self.encryption_keyring.decrypt(
            envelope,
            patient_id=str(document["patient_id"]),
            document_id=str(document["record_id"]),
            version=int(document.get("version", 1)),
            content_type="medical-record",
        )

    def _record_commitment_for_verification(self, stored: Mapping[str, Any], expected_hash: str) -> str:
        plaintext = self._record_plaintext(stored)
        if expected_hash.startswith("hmac-sha256:"):
            parts = expected_hash.split(":", 2)
            if len(parts) != 3:
                raise EncryptionError("Record commitment format is invalid")
            return self.encryption_keyring.commitment(plaintext, key_id=parts[1])
        return record_hash(plaintext)

    def get_records(
        self, patient_id: str, *, limit: int = 100, offset: int = 0, record_type: str | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"patient_id": patient_id}
        if record_type:
            query["record_type"] = record_type
        cursor = self.records.find(query)
        records = [self._decode_record(record) for record in cursor]
        records.sort(key=lambda item: (self._sort_date(item.get("occurred_at")), str(item.get("record_id", ""))))
        return records[offset : offset + limit]

    @staticmethod
    def _sort_date(value: Any) -> str:
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value or "")

    def get_record(self, patient_id: str, record_id: str) -> dict[str, Any] | None:
        document = self.records.find_one({"patient_id": patient_id, "record_id": record_id})
        return self._decode_record(document)

    def has_record_successor(self, patient_id: str, record_id: str) -> bool:
        return self.records.find_one(
            {"patient_id": patient_id, "supersedes_record_id": record_id}, {"_id": 1}
        ) is not None

    def list_checkpoints(self, patient_id: str, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        cursor = self.checkpoints.find({"patient_id": patient_id}).sort("created_at", -1).skip(offset).limit(limit)
        return [self._without_mongo_id(checkpoint) for checkpoint in cursor]

    def checkpoint_patient(self, patient_id: str) -> Checkpoint:
        self._validate_patient_id(patient_id)
        if not self.patients.find_one({"patient_id": patient_id}, {"_id": 1}):
            raise PatientNotFound("patient does not exist")
        heads = {
            head["ledger_type"]: {"index": head["index"], "current_hash": head["current_hash"]}
            for head in self.heads.find({"patient_id": patient_id})
        }
        if set(heads) != {"medical", "audit"}:
            raise RuntimeError("both ledger heads are required for a checkpoint")
        checkpoint = create_checkpoint(patient_id=patient_id, heads=heads, signing_key=self.signing_key)
        try:
            export_path = export_checkpoint(checkpoint, self.checkpoint_dir)
        except OSError:
            raise CheckpointExportError("signed checkpoint could not be exported") from None
        self.checkpoints.insert_one(
            {
                **checkpoint.to_document(),
                "created_at": checkpoint.created_at,
                "export_path": str(export_path),
            }
        )
        return checkpoint

    def load_external_checkpoint(self, patient_id: str) -> Checkpoint | None:
        latest = self.checkpoints.find_one(
            {"patient_id": patient_id}, sort=[("created_at", -1)]
        )
        if not latest:
            return None
        try:
            return load_checkpoint(latest["export_path"])
        except (OSError, KeyError, ValueError):
            return None

    def verify_patient(self, patient_id: str, checkpoint: Checkpoint | None = None) -> VerificationResult:
        checkpoint = checkpoint if checkpoint is not None else self.load_external_checkpoint(patient_id)
        return verify_ledgers(
            patient_id=patient_id,
            medical_blocks=self.list_blocks(patient_id, "medical"),
            audit_blocks=self.list_blocks(patient_id, "audit"),
            records=self.list_records(patient_id),
            record_commitment=self._record_commitment_for_verification,
            keyring=self.keyring,
            checkpoint=checkpoint,
        )

    def migrate_plaintext_documents(self) -> dict[str, Any]:
        """Encrypt legacy patient and record documents in place; decrypt remains reversible."""
        result: dict[str, Any] = {"patients_migrated": 0, "records_migrated": 0, "failed": []}
        for document in self.patients.find(
            {"synthetic": True, "encrypted_profile": {"$exists": False}}
        ).batch_size(100):
            patient_id = str(document.get("patient_id", ""))
            version = int(document.get("profile_version", 1))
            profile = {key: value for key, value in document.items() if key != "_id"}
            try:
                envelope = self.encryption_keyring.encrypt(
                    profile, patient_id=patient_id, document_id=patient_id, version=version,
                    content_type="patient-profile",
                )
                keep = {key: value for key, value in profile.items()
                        if key in {"patient_id", "synthetic", "created_at"}}
                update = {**keep, "profile_version": version, "encrypted_profile": envelope}
                unset = {key: "" for key in profile if key not in keep}
                operation = {"$set": update}
                if unset:
                    operation["$unset"] = unset
                migrated = self.patients.update_one(
                    {"_id": document["_id"], "encrypted_profile": {"$exists": False}}, operation
                )
                if migrated.modified_count:
                    self.patient_versions.update_one(
                        {"patient_id": patient_id, "version": version},
                        {"$setOnInsert": {"patient_id": patient_id, "version": version,
                                           "created_at": profile.get("created_at", utcnow()),
                                           "actor_id": "encryption-migration", "encrypted_profile": envelope}},
                        upsert=True,
                    )
                    result["patients_migrated"] += 1
            except Exception as error:
                result["failed"].append({"document_type": "patient", "patient_id": patient_id,
                                         "error": type(error).__name__})
        for document in self.records.find(
            {"synthetic": True, "encrypted_payload": {"$exists": False}}
        ).batch_size(100):
            patient_id = str(document.get("patient_id", ""))
            record_id = str(document.get("record_id", ""))
            version = int(document.get("version", 1))
            plaintext = {key: value for key, value in document.items() if key != "_id"}
            try:
                envelope = self.encryption_keyring.encrypt(
                    plaintext, patient_id=patient_id, document_id=record_id, version=version,
                    content_type="medical-record",
                )
                keep = {key: value for key, value in plaintext.items()
                        if key in {"patient_id", "record_id", "record_type", "occurred_at", "version",
                                   "supersedes_record_id", "synthetic", "created_at"}}
                update = {**keep, "encrypted_payload": envelope}
                unset = {key: "" for key in plaintext if key not in keep}
                operation = {"$set": update}
                if unset:
                    operation["$unset"] = unset
                migrated = self.records.update_one(
                    {"_id": document["_id"], "encrypted_payload": {"$exists": False}}, operation
                )
                result["records_migrated"] += migrated.modified_count
            except Exception as error:
                result["failed"].append({"document_type": "record", "patient_id": patient_id,
                                         "record_id": record_id, "error": type(error).__name__})
        return result
