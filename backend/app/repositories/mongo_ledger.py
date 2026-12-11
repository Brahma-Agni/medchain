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
from app.crypto.keys import KeyRing, SigningKey
from app.domain.ledgers.blocks import GENESIS_PREVIOUS_HASH, LedgerBlock, LedgerType, build_block
from app.domain.ledgers.checkpoints import Checkpoint, create_checkpoint, export_checkpoint, load_checkpoint
from app.domain.ledgers.verification import VerificationResult, verify_ledgers

PATIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class PatientNotFound(LookupError):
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
        checkpoint_dir: str | Path,
    ) -> None:
        self.client = client
        self.db = client[database_name]
        self.signing_key = signing_key
        self.keyring = keyring
        self.keyring.add_base64(signing_key.key_id, signing_key.public_key_b64)
        self.checkpoint_dir = Path(checkpoint_dir)
        self.patients = self.db["patients"]
        self.doctors = self.db["doctors"]
        self.organizations = self.db["organizations"]
        self.records = self.db["medical_records"]
        self.medical_blocks = self.db["medical_blocks"]
        self.audit_blocks = self.db["audit_blocks"]
        self.heads = self.db["ledger_heads"]
        self.idempotency = self.db["idempotency_records"]
        self.checkpoints = self.db["integrity_checkpoints"]
        self.legacy_imports = self.db["legacy_imports"]
        self.users = self.db["users"]
        self.user_sessions = self.db["user_sessions"]
        self.access_tokens = self.db["access_tokens"]
        self.security_events = self.db["security_events"]
        self.rate_limits = self.db["rate_limits"]
        self.demo_tamper_backups = self.db["demo_tamper_backups"]
        self.ensure_indexes()

    def ensure_indexes(self) -> None:
        self.patients.create_index([("patient_id", ASCENDING)], unique=True)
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

    def _insert_genesis(self, session: Any, patient_id: str, ledger_type: LedgerType, event_id: str) -> dict[str, Any]:
        block = build_block(
            signing_key=self.signing_key,
            patient_id=patient_id,
            ledger_type=ledger_type,
            index=0,
            event_id=event_id,
            event_type="PATIENT_REGISTERED",
            previous_hash=GENESIS_PREVIOUS_HASH,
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

    def register_patient(self, patient_id: str, profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Create synthetic patient identity and both shared-event genesis blocks."""
        self._validate_patient_id(patient_id)
        profile_document = dict(profile or {})
        if profile_document.get("patient_id", patient_id) != patient_id:
            raise ValueError("profile patient_id must match the registration patient_id")
        profile_document["patient_id"] = patient_id
        profile_document["synthetic"] = True
        event_id = f"REG-{uuid4()}"

        def operation(session: Any) -> dict[str, Any]:
            existing = self.patients.find_one({"patient_id": patient_id}, session=session)
            if existing:
                display_name = profile_document.get("display_name")
                if display_name and existing.get("display_name") != display_name:
                    self.patients.update_one(
                        {"patient_id": patient_id}, {"$set": {"display_name": display_name}}, session=session
                    )
                    existing["display_name"] = display_name
                return {key: value for key, value in existing.items() if key != "_id"}
            profile_document["created_at"] = utcnow()
            self.patients.insert_one(dict(profile_document), session=session)
            medical = self._insert_genesis(session, patient_id, "medical", event_id)
            audit = self._insert_genesis(session, patient_id, "audit", event_id)
            return {"patient": profile_document, "medical_genesis": medical, "audit_genesis": audit}

        try:
            result = self._run_transaction(operation)
        except Exception:
            # A concurrent idempotent registration may win the unique patient index.
            if not self.patients.find_one({"patient_id": patient_id}):
                raise
            result = {key: value for key, value in self.patients.find_one({"patient_id": patient_id}).items() if key != "_id"}
        self.checkpoint_patient(patient_id)
        return result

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
        fingerprint = self._fingerprint(document)
        operation_name = "create_medical_record"
        idem_id = self._idempotency_identity(patient_id, operation_name, idempotency_key)
        event_id = f"RECORD-{uuid4()}"
        created_at = utcnow()
        stored_document = {**document, "created_at": created_at}
        content_hash = record_hash(stored_document)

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
                    "record": {key: value for key, value in stored_record.items() if key != "_id"},
                    "medical_block": {key: value for key, value in medical.items() if key != "_id"},
                    "audit_block": {key: value for key, value in audit.items() if key != "_id"},
                }

            if not self.patients.find_one({"patient_id": patient_id}, session=session):
                raise PatientNotFound("patient ledger has not been registered")
            stored = stored_document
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
            return {"record": stored, "medical_block": medical, "audit_block": audit}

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
            {key: value for key, value in patient.items() if key in public_fields}
            for patient in cursor
        ]

    def get_patient(self, patient_id: str) -> dict[str, Any] | None:
        return self._without_mongo_id(self.patients.find_one({"patient_id": patient_id, "synthetic": True}))

    def get_records(
        self, patient_id: str, *, limit: int = 100, offset: int = 0, record_type: str | None = None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"patient_id": patient_id}
        if record_type:
            query["record_type"] = record_type
        cursor = self.records.find(query).sort([("occurred_at", ASCENDING), ("record_id", ASCENDING)]).skip(offset).limit(limit)
        return [self._without_mongo_id(record) for record in cursor]

    def get_record(self, patient_id: str, record_id: str) -> dict[str, Any] | None:
        return self._without_mongo_id(self.records.find_one({"patient_id": patient_id, "record_id": record_id}))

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
            keyring=self.keyring,
            checkpoint=checkpoint,
        )
