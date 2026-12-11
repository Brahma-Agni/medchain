"""Versioned patient, ledger, and demo-seed API."""

from __future__ import annotations

from functools import lru_cache
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4
import hashlib

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from app.core.config import (
    CHECKPOINT_DIR,
    DEMO_MODE,
    MEDCHAIN_DEMO_USERS_JSON,
    MEDCHAIN_ENCRYPTION_KEY_ID,
    MEDCHAIN_ENCRYPTION_KEYS_JSON,
    MEDCHAIN_PUBLIC_BASE_URL,
    MEDCHAIN_SIGNING_KEY_ID,
    MEDCHAIN_SIGNING_PRIVATE_KEY_B64,
    MONGODB_DB_NAME,
    MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    MONGODB_URL,
    MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON,
)
from app.crypto.keys import SigningKey, load_keyring
from app.crypto.encryption import EncryptionError, EncryptionKeyring
from app.domain.seed import seed_synthetic_dataset
from app.domain.migration import ImportValidationError, import_synthetic_records
from app.domain.patient_import import PatientImportError, import_patients, preview_patient_import
from app.domain.tamper import TamperConflict, restore_demo_record, tamper_demo_record
from app.domain.security import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceeded,
    authenticate_session,
    audit_patient_action,
    authorize,
    ensure_demo_users,
    issue_qr_token,
    login as authenticate_login,
    revoke_qr_token,
    validate_qr_token,
    record_security_event,
)
from app.repositories.mongo_ledger import MongoLedgerRepository, PatientAlreadyExists, PatientNotFound

router = APIRouter(prefix="/api/v1")


class ImportRequest(BaseModel):
    source_system: str = Field(min_length=1, max_length=120)
    synthetic: bool
    content: str = Field(max_length=1_100_000)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)


class SyntheticRecordRequest(BaseModel):
    synthetic: bool
    record_type: Literal["consultation", "diagnosis", "lab_report", "prescription", "history"]
    occurred_at: datetime
    summary: str = Field(min_length=1, max_length=500)
    notes: str = Field(default="", max_length=2000)


class PatientCreateRequest(BaseModel):
    patient_id: str | None = Field(default=None, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    date_of_birth: str | None = Field(default=None, max_length=10)
    sex: str | None = Field(default=None, max_length=40)
    allergies: list[str] = Field(default_factory=list, max_length=50)
    conditions: list[str] = Field(default_factory=list, max_length=50)
    provider_id: str | None = Field(default=None, max_length=80)
    organization_id: str | None = Field(default=None, max_length=80)
    status: str = Field(default="active", max_length=40)
    synthetic: bool = True


class PatientUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    date_of_birth: str | None = Field(default=None, max_length=10)
    sex: str | None = Field(default=None, max_length=40)
    allergies: list[str] | None = Field(default=None, max_length=50)
    conditions: list[str] | None = Field(default=None, max_length=50)
    provider_id: str | None = Field(default=None, max_length=80)
    organization_id: str | None = Field(default=None, max_length=80)
    status: str | None = Field(default=None, max_length=40)
    synthetic: bool | None = None


class PatientImportRequest(BaseModel):
    source_format: Literal["csv", "json"]
    source_system: str = Field(min_length=1, max_length=120)
    synthetic: bool
    content: str = Field(max_length=1_000_000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class QRIssueRequest(BaseModel):
    scopes: list[str] = Field(min_length=1, max_length=5)
    expires_in_minutes: int = Field(default=15, ge=1, le=60)
    max_uses: int = Field(default=1, ge=1, le=20)


class QRValidationRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class DemoTamperRequest(BaseModel):
    record_id: str = Field(min_length=1, max_length=80)


@lru_cache(maxsize=1)
def _repository() -> MongoLedgerRepository:
    if not MEDCHAIN_SIGNING_PRIVATE_KEY_B64:
        raise HTTPException(status_code=503, detail="Ledger signing key is not configured")
    try:
        signing_key = SigningKey.from_base64(MEDCHAIN_SIGNING_KEY_ID, MEDCHAIN_SIGNING_PRIVATE_KEY_B64)
        keyring = load_keyring(MEDCHAIN_TRUSTED_PUBLIC_KEYS_JSON)
        encryption_keyring = EncryptionKeyring.from_json(MEDCHAIN_ENCRYPTION_KEY_ID, MEDCHAIN_ENCRYPTION_KEYS_JSON)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="Ledger signing configuration is invalid") from None
    client = MongoClient(
        MONGODB_URL,
        serverSelectionTimeoutMS=MONGODB_SERVER_SELECTION_TIMEOUT_MS,
        tz_aware=True,
    )
    repository = MongoLedgerRepository(
        client=client,
        database_name=MONGODB_DB_NAME,
        signing_key=signing_key,
        keyring=keyring,
        encryption_keyring=encryption_keyring,
        checkpoint_dir=CHECKPOINT_DIR,
    )
    if DEMO_MODE:
        try:
            ensure_demo_users(repository, MEDCHAIN_DEMO_USERS_JSON)
            migration_key = "consent-to-role-access-v1"
            if repository.db["policy_migrations"].find_one({"_id": migration_key}) is None:
                repository.access_tokens.update_many(
                    {"revoked_at": None},
                    {"$set": {"revoked_at": datetime.now(timezone.utc)}},
                )
                repository.db["policy_migrations"].insert_one({"_id": migration_key, "applied_at": datetime.now(timezone.utc)})
                record_security_event(repository, action="LEGACY_QR_REVOKE", outcome="ALLOWED")
        except ValueError:
            raise HTTPException(status_code=503, detail="Demo user configuration is invalid") from None
    return repository


def current_user(request: Request, repository: MongoLedgerRepository = Depends(_repository)) -> dict[str, Any]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    authorization_header = request.headers.get("authorization", "")
    scheme, _, raw_token = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        record_security_event(
            repository,
            action="AUTHENTICATION",
            outcome="DENIED",
            source_ip=request.client.host if request.client else None,
        )
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        return authenticate_session(repository, raw_token)
    except AuthenticationError:
        record_security_event(
            repository,
            action="AUTHENTICATION",
            outcome="DENIED",
            source_ip=request.client.host if request.client else None,
        )
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"}) from None


def optional_current_user(request: Request, repository: MongoLedgerRepository = Depends(_repository)) -> dict[str, Any] | None:
    if not request.headers.get("authorization", "").strip():
        return None
    try:
        return current_user(request, repository)
    except HTTPException as error:
        if error.status_code != 401:
            raise
        return None


def patient_access(permission: str):
    def dependency(
        patient_id: str,
        user: dict[str, Any] = Depends(current_user),
        repository: MongoLedgerRepository = Depends(_repository),
    ) -> dict[str, Any]:
        try:
            authorize(repository, user=user, permission=permission, patient_id=patient_id)
        except AuthorizationError:
            raise HTTPException(status_code=404, detail="Patient not found") from None
        event_type = {
            "patient:read": "RECORD_READ",
            "patient:history": "PATIENT_READ",
            "records:read": "RECORD_READ",
            "ledger:read": "LEDGER_READ",
            "audit:read": "AUDIT_READ",
            "verify": "INTEGRITY_VERIFICATION",
        }.get(permission)
        if event_type:
            try:
                audit_patient_action(repository, patient_id=patient_id, event_type=event_type, actor_id=user["user_id"])
            except EncryptionError:
                record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                                      user_id=user["user_id"], patient_id=patient_id)
                raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None
            except RuntimeError:
                raise HTTPException(status_code=503, detail="Required audit could not be recorded") from None
        return user

    return dependency


def admin_access(
    request: Request,
    user: dict[str, Any] = Depends(current_user),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if user.get("role") != "hospital_admin":
        record_security_event(
            repository,
            action="ADMIN_OPERATION",
            outcome="DENIED",
            user_id=user.get("user_id"),
            source_ip=request.client.host if request.client else None,
        )
        raise HTTPException(status_code=403, detail="Access denied")
    return user


def _require_patient(repository: MongoLedgerRepository, patient_id: str, actor_id: str | None = None) -> dict[str, Any]:
    try:
        patient = repository.get_patient(patient_id)
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=actor_id, patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


def _get_patient_records(repository: MongoLedgerRepository, patient_id: str, actor_id: str | None = None) -> list[dict[str, Any]]:
    try:
        return repository.get_records(patient_id)
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=actor_id, patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted record data could not be authenticated") from None


def _validate_profile_lists(profile: dict[str, Any]) -> None:
    for field in ("allergies", "conditions"):
        values = profile.get(field)
        if values is None:
            if field in profile:
                profile[field] = []
            continue
        if len(values) > 50 or any(not value.strip() or len(value.strip()) > 240 for value in values):
            raise HTTPException(status_code=422, detail=f"{field} entries must contain 1-240 characters")
        profile[field] = [value.strip() for value in values]


def _verification_document(result: Any) -> dict[str, Any]:
    return {
        "status": result.status.value,
        "checked_blocks": result.checked_blocks,
        "checked_records": result.checked_records,
        "issues": [
            {
                "category": issue.category,
                "message": issue.message,
                "ledger_type": issue.ledger_type,
                "index": issue.index,
            }
            for issue in result.issues
        ],
    }


@router.post("/demo/seed")
def seed_demo_dataset(
    _user: dict[str, Any] = Depends(admin_access), repository: MongoLedgerRepository = Depends(_repository)
) -> dict[str, int]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        counts = seed_synthetic_dataset(repository)
        record_security_event(repository, action="SYNTHETIC_SEED", outcome="ALLOWED", user_id=_user["user_id"])
        return counts
    except Exception:
        # Do not return database or signing configuration details to the caller.
        raise HTTPException(status_code=503, detail="Synthetic demo seed failed") from None


@router.post("/demo/patients/{patient_id}/tamper")
def tamper_demo_patient_record(
    patient_id: str,
    request: DemoTamperRequest,
    user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        tamper_demo_record(repository, patient_id=patient_id, record_id=request.record_id, actor_id=user["user_id"])
        return {"tampered": True, "verification": _verification_document(repository.verify_patient(patient_id))}
    except LookupError:
        raise HTTPException(status_code=404, detail="Synthetic record not found") from None
    except TamperConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from None


@router.post("/demo/patients/{patient_id}/tamper/reset")
def reset_demo_patient_tamper(
    patient_id: str,
    request: DemoTamperRequest,
    user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    restored = restore_demo_record(
        repository, patient_id=patient_id, record_id=request.record_id, actor_id=user["user_id"]
    )
    return {"restored": restored, "verification": _verification_document(repository.verify_patient(patient_id))}


@router.get("/patients")
def list_patients(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(current_user),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if _user.get("role") not in {"doctor", "hospital_admin"}:
        record_security_event(repository, action="PATIENT_DIRECTORY_READ", outcome="DENIED", user_id=_user.get("user_id"))
        raise HTTPException(status_code=403, detail="Access denied")
    record_security_event(repository, action="PATIENT_DIRECTORY_READ", outcome="ALLOWED", user_id=_user["user_id"])
    try:
        patients = repository.list_patients(limit=limit, offset=offset)
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED", user_id=_user.get("user_id"))
        raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None
    return {"items": patients, "limit": limit, "offset": offset}


@router.post("/patients", status_code=201)
def create_patient(
    request: PatientCreateRequest,
    user: dict[str, Any] = Depends(current_user),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    try:
        authorize(repository, user=user, permission="patient:create")
    except AuthorizationError:
        raise HTTPException(status_code=403, detail="Access denied") from None
    if request.synthetic is not True:
        raise HTTPException(status_code=422, detail="Only fictional synthetic patients can be created")
    patient_id = request.patient_id or f"PAT-{uuid4().hex[:8].upper()}"
    profile = request.model_dump(exclude={"patient_id", "synthetic"}, exclude_none=True)
    _validate_profile_lists(profile)
    if profile.get("date_of_birth"):
        try:
            datetime.strptime(profile["date_of_birth"], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="date_of_birth must use YYYY-MM-DD") from None
    if repository.patients.find_one({"patient_id": patient_id}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="Patient ID already exists")
    try:
        created = repository.register_patient(patient_id, profile, allow_existing=False)
        record_security_event(repository, action="PATIENT_CREATED", outcome="ALLOWED",
                              user_id=user["user_id"], patient_id=patient_id)
        return created["patient"]
    except PatientAlreadyExists:
        raise HTTPException(status_code=409, detail="Patient ID already exists") from None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=503, detail="Patient could not be created") from None


@router.post("/patients/import/preview")
def preview_patients(
    request: PatientImportRequest,
    _user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if request.synthetic is not True:
        raise HTTPException(status_code=422, detail="Only synthetic patient files can be imported")
    try:
        return preview_patient_import(repository, source_format=request.source_format, content=request.content)
    except PatientImportError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/patients/import")
def import_patient_batch(
    request: PatientImportRequest,
    user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if request.synthetic is not True:
        raise HTTPException(status_code=422, detail="Only synthetic patient files can be imported")
    key = request.idempotency_key or hashlib.sha256(request.content.encode("utf-8")).hexdigest()
    record_security_event(repository, action="PATIENT_IMPORT_STARTED", outcome="ALLOWED", user_id=user["user_id"])
    try:
        report = import_patients(
            repository, source_format=request.source_format, content=request.content,
            source_system=request.source_system, imported_by=user["user_id"], idempotency_key=key,
        )
        record_security_event(repository, action="PATIENT_IMPORT_COMPLETED", outcome="ALLOWED", user_id=user["user_id"])
        return report
    except PatientImportError as error:
        record_security_event(repository, action="PATIENT_IMPORT_COMPLETED", outcome="DENIED", user_id=user["user_id"])
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/patients/imports/{job_id}")
def get_patient_import(job_id: str, _user: dict[str, Any] = Depends(admin_access),
                       repository: MongoLedgerRepository = Depends(_repository)) -> dict[str, Any]:
    job = repository.patient_import_jobs.find_one({"job_id": job_id}, {"_id": 0, "idempotency_key": 0})
    if not job:
        raise HTTPException(status_code=404, detail="Import job not found")
    return job


@router.get("/patients/{patient_id}/versions")
def get_patient_versions(
    patient_id: str,
    _user: dict[str, Any] = Depends(patient_access("patient:history")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    try:
        return {"items": repository.list_patient_versions(patient_id)}
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED", patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None


@router.put("/patients/{patient_id}")
def update_patient(
    patient_id: str,
    request: PatientUpdateRequest,
    user: dict[str, Any] = Depends(patient_access("patient:update")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    existing = _require_patient(repository, patient_id, user.get("user_id"))
    changes = request.model_dump(exclude_unset=True, exclude={"synthetic"})
    if request.synthetic is False:
        raise HTTPException(status_code=422, detail="Only fictional synthetic patients can be updated")
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one patient field to update")
    if "display_name" in changes and (not changes["display_name"] or not changes["display_name"].strip()):
        raise HTTPException(status_code=422, detail="display_name cannot be blank")
    _validate_profile_lists(changes)
    if changes.get("date_of_birth"):
        try:
            datetime.strptime(changes["date_of_birth"], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="date_of_birth must use YYYY-MM-DD") from None
    try:
        updated = repository.update_patient_profile(patient_id, changes, actor_id=user["user_id"])
        record_security_event(repository, action="PATIENT_UPDATED", outcome="ALLOWED",
                              user_id=user["user_id"], patient_id=patient_id)
        return updated
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=user["user_id"], patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None
    except RuntimeError:
        raise HTTPException(status_code=409, detail="Patient changed during update; reload and try again") from None


@router.get("/patients/{patient_id}")
def get_patient(
    patient_id: str,
    _user: dict[str, Any] = Depends(patient_access("patient:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    return _require_patient(repository, patient_id, _user.get("user_id"))


@router.get("/patients/{patient_id}/records")
def get_records(
    patient_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    record_type: str | None = Query(default=None, max_length=40),
    _user: dict[str, Any] = Depends(patient_access("records:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id, _user.get("user_id"))
    try:
        records = repository.get_records(patient_id, limit=limit, offset=offset, record_type=record_type)
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=_user.get("user_id"), patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted record data could not be authenticated") from None
    return {"items": records, "limit": limit, "offset": offset}


def _save_synthetic_record(
    *, patient_id: str, request: SyntheticRecordRequest, user: dict[str, Any], repository: MongoLedgerRepository,
    record_id: str, version: int, supersedes_record_id: str | None, event_type: str | None = None,
) -> dict[str, Any]:
    if not request.synthetic:
        raise HTTPException(status_code=422, detail="Only fictional synthetic demo records are accepted")
    if request.occurred_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="occurred_at must include a timezone")
    if not request.summary.strip():
        raise HTTPException(status_code=422, detail="summary cannot be blank")
    occurred_at = request.occurred_at.astimezone(timezone.utc)
    record = {
        "record_id": record_id,
        "patient_id": patient_id,
        "record_type": request.record_type,
        "occurred_at": occurred_at,
        "summary": request.summary.strip(),
        "payload": {"notes": request.notes.strip()},
        "version": version,
        "supersedes_record_id": supersedes_record_id,
        "status": "active",
        "synthetic": True,
        "created_by": user["user_id"],
    }
    try:
        result = repository.create_medical_record(
            record,
            idempotency_key=str(uuid4()),
            medical_event_type=event_type,
            audit_event_type="RECORD_UPDATED" if supersedes_record_id else "RECORD_CREATED",
            actor_id=user["user_id"],
        )
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="This record version was amended by another request") from None
    except Exception:
        raise HTTPException(status_code=503, detail="Record could not be saved") from None
    try:
        repository.checkpoint_patient(patient_id)
    except Exception:
        raise HTTPException(status_code=503, detail="Record saved, but its signed checkpoint could not be refreshed") from None
    return result["record"]


@router.post("/patients/{patient_id}/records", status_code=201)
def create_patient_record(
    patient_id: str,
    request: SyntheticRecordRequest,
    user: dict[str, Any] = Depends(patient_access("records:create")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id, user.get("user_id"))
    record_id = f"REC-{patient_id[-4:]}-{uuid4().hex[:12]}"
    return _save_synthetic_record(
        patient_id=patient_id, request=request, user=user, repository=repository,
        record_id=record_id, version=1, supersedes_record_id=None,
    )


@router.post("/patients/{patient_id}/records/{record_id}/amend", status_code=201)
def amend_patient_record(
    patient_id: str,
    record_id: str,
    request: SyntheticRecordRequest,
    user: dict[str, Any] = Depends(patient_access("records:amend")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    previous = repository.get_record(patient_id, record_id)
    if previous is None:
        raise HTTPException(status_code=404, detail="Record not found")
    if repository.has_record_successor(patient_id, record_id):
        raise HTTPException(status_code=409, detail="Amend the latest record version")
    version = int(previous.get("version", 1)) + 1
    amended_id = f"REC-{patient_id[-4:]}-{uuid4().hex[:12]}"
    return _save_synthetic_record(
        patient_id=patient_id, request=request, user=user, repository=repository,
        record_id=amended_id, version=version, supersedes_record_id=record_id,
        event_type="MEDICAL_RECORD_AMENDED",
    )


@router.get("/patients/{patient_id}/bundle")
def get_patient_bundle(
    patient_id: str,
    user: dict[str, Any] = Depends(patient_access("records:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    patient = _require_patient(repository, patient_id, user.get("user_id"))
    records = _get_patient_records(repository, patient_id, user.get("user_id"))
    try:
        audit_patient_action(
            repository,
            patient_id=patient_id,
            event_type="INTEGRITY_VERIFICATION",
            actor_id=user["user_id"],
        )
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Required audit could not be recorded") from None
    verification = repository.verify_patient(patient_id)
    return {
        "patient": patient,
        "records": records,
        "timeline": records,
        "verification": _verification_document(verification),
    }


@router.get("/patients/{patient_id}/timeline")
def get_timeline(
    patient_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(patient_access("records:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id, _user.get("user_id"))
    try:
        records = repository.get_records(patient_id, limit=limit, offset=offset)
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=_user.get("user_id"), patient_id=patient_id)
        raise HTTPException(status_code=503, detail="Encrypted record data could not be authenticated") from None
    return {"items": records, "limit": limit, "offset": offset, "order": "occurred_at_ascending"}


@router.get("/patients/{patient_id}/medical-ledger")
def get_medical_ledger(
    patient_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(patient_access("ledger:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    blocks = repository.list_blocks(patient_id, "medical")[offset : offset + limit]
    return {"items": blocks, "limit": limit, "offset": offset}


@router.get("/patients/{patient_id}/audit-ledger")
def get_audit_ledger(
    patient_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(patient_access("audit:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    blocks = repository.list_blocks(patient_id, "audit")[offset : offset + limit]
    return {"items": blocks, "limit": limit, "offset": offset}


@router.get("/patients/{patient_id}/access-history")
def get_access_history(
    patient_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(patient_access("audit:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    blocks = repository.list_blocks(patient_id, "audit")
    sensitive = [block for block in blocks if block["event_type"] in {
        "RECORD_READ", "ACCESS_DENIED", "QR_ISSUED", "QR_REVOKED", "CONSENT_GRANTED",
        "CONSENT_REVOKED", "CONSENT_READ", "QR_READ", "INTEGRITY_VERIFICATION", "ACCESS_GRANTED", "AUDIT_READ",
    }]
    return {"items": sensitive[offset : offset + limit], "limit": limit, "offset": offset}


@router.get("/patients/{patient_id}/checkpoints")
def get_checkpoints(
    patient_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(patient_access("ledger:read")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    checkpoints = repository.list_checkpoints(patient_id, limit=limit, offset=offset)
    for checkpoint in checkpoints:
        checkpoint.pop("export_path", None)
    return {"items": checkpoints, "limit": limit, "offset": offset}


@router.post("/patients/{patient_id}/verify")
def verify_patient(
    patient_id: str,
    _user: dict[str, Any] = Depends(patient_access("verify")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    try:
        result = repository.verify_patient(patient_id)
        if any(issue.category == "record_decryption" for issue in result.issues):
            record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                                  user_id=_user.get("user_id"), patient_id=patient_id)
        return _verification_document(result)
    except PatientNotFound:
        raise HTTPException(status_code=404, detail="Patient not found") from None


def _run_import(source_type: str, request: ImportRequest, repository: MongoLedgerRepository, imported_by: str) -> dict[str, Any]:
    try:
        return import_synthetic_records(
            repository,
            source_type=source_type,
            source_system=request.source_system,
            content=request.content,
            declared_synthetic=request.synthetic,
            imported_by=imported_by,
        )
    except ImportValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/migration/csv")
def import_csv(
    request: ImportRequest,
    _user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    return _run_import("csv", request, repository, _user["user_id"])


@router.post("/migration/json")
def import_json(
    request: ImportRequest,
    _user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    return _run_import("json", request, repository, _user["user_id"])


@router.post("/migration/fhir")
def import_fhir(
    request: ImportRequest,
    _user: dict[str, Any] = Depends(admin_access),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    return _run_import("fhir", request, repository, _user["user_id"])


@router.post("/auth/login")
def login(request: LoginRequest, http_request: Request, repository: MongoLedgerRepository = Depends(_repository)) -> dict[str, Any]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    source_ip = http_request.client.host if http_request.client else "unknown"
    try:
        response = authenticate_login(repository, username=request.username, password=request.password, source_ip=source_ip)
    except RateLimitExceeded:
        raise HTTPException(status_code=429, detail="Too many login attempts") from None
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Invalid username or password") from None
    return response


@router.post("/patients/{patient_id}/qr")
def create_qr(
    patient_id: str,
    request: QRIssueRequest,
    user: dict[str, Any] = Depends(patient_access("qr:issue")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    try:
        return issue_qr_token(
            repository,
            patient_id=patient_id,
            issuer=user,
            scopes=request.scopes,
            expires_in_minutes=request.expires_in_minutes,
            max_uses=request.max_uses,
            public_base_url=MEDCHAIN_PUBLIC_BASE_URL,
        )
    except AuthorizationError:
        raise HTTPException(status_code=403, detail="Access denied") from None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/patients/{patient_id}/qr")
def list_patient_qr_credentials(
    patient_id: str,
    user: dict[str, Any] = Depends(patient_access("qr:revoke")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    _require_patient(repository, patient_id)
    items = list(
        repository.access_tokens.find(
            {"patient_id": patient_id},
            {"_id": 0, "token_hash": 0},
        ).sort("created_at", -1)
    )
    try:
        audit_patient_action(repository, patient_id=patient_id, event_type="QR_READ", actor_id=user["user_id"])
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Required audit could not be recorded") from None
    return {"items": items}


@router.post("/patients/{patient_id}/qr/{token_id}/revoke")
def remove_qr(
    patient_id: str,
    token_id: str,
    user: dict[str, Any] = Depends(patient_access("qr:revoke")),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, bool]:
    try:
        revoked = revoke_qr_token(repository, patient_id=patient_id, token_id=token_id, user=user)
    except AuthorizationError:
        raise HTTPException(status_code=404, detail="Access token not found") from None
    return {"revoked": revoked}


@router.post("/access/validate")
def validate_access(
    request: QRValidationRequest,
    http_request: Request,
    user: dict[str, Any] | None = Depends(optional_current_user),
    repository: MongoLedgerRepository = Depends(_repository),
) -> dict[str, Any]:
    if not DEMO_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    source_ip = http_request.client.host if http_request.client else "unknown"
    try:
        return validate_qr_token(repository, token=request.token, user=user, source_ip=source_ip)
    except RateLimitExceeded:
        raise HTTPException(status_code=429, detail="Too many access attempts") from None
    except AuthenticationError:
        raise HTTPException(status_code=401, detail="Invalid or unavailable access token") from None
    except AuthorizationError:
        raise HTTPException(status_code=403, detail="Access denied") from None
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Required audit could not be recorded") from None
    except EncryptionError:
        record_security_event(repository, action="DECRYPTION_FAILURE", outcome="DENIED",
                              user_id=user.get("user_id") if user else None)
        raise HTTPException(status_code=503, detail="Encrypted patient data could not be authenticated") from None
