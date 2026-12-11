"""Demo authentication, role checks, opaque QR credentials, and audit."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from urllib.parse import quote
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.crypto.canonical import utcnow
from app.repositories.mongo_ledger import MongoLedgerRepository

ROLES = {"patient", "doctor", "lab_technician", "hospital_admin", "auditor", "researcher"}
QR_SCOPES = {"patient:read", "records:read", "ledger:read", "audit:read", "verify"}
PASSWORD_ROUNDS = 310_000


class AuthenticationError(ValueError):
    pass


class AuthorizationError(PermissionError):
    pass


class RateLimitExceeded(RuntimeError):
    pass


def _password_hash(password: str, salt: bytes) -> str:
    raw = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)
    return base64.b64encode(raw).decode("ascii")


def ensure_demo_users(repository: MongoLedgerRepository, encoded_users: str) -> None:
    try:
        users = json.loads(encoded_users)
    except json.JSONDecodeError:
        raise ValueError("demo user configuration must be valid JSON") from None
    if not isinstance(users, dict):
        raise ValueError("demo user configuration must be an object")
    for username, data in users.items():
        if not isinstance(username, str) or not isinstance(data, dict):
            raise ValueError("demo user configuration is invalid")
        password = data.get("password")
        role = data.get("role")
        patient_id = data.get("patient_id")
        if not isinstance(password, str) or len(password) < 12 or role not in ROLES:
            raise ValueError("demo users require a 12-character password and a supported role")
        if role == "patient" and not isinstance(patient_id, str):
            raise ValueError("patient demo users require a patient_id")
        salt = secrets.token_bytes(16)
        repository.users.update_one(
            {"username": username},
            {
                "$set": {
                    "username": username,
                    "role": role,
                    "patient_id": patient_id,
                    "password_salt": base64.b64encode(salt).decode("ascii"),
                    "password_hash": _password_hash(password, salt),
                    "active": True,
                    "updated_at": utcnow(),
                },
                "$setOnInsert": {"user_id": f"USR-{uuid4()}", "created_at": utcnow()},
            },
            upsert=True,
        )


def _rate_key(action: str, subject: str) -> str:
    return hashlib.sha256(f"{action}\0{subject}".encode()).hexdigest()


def consume_rate_limit(
    repository: MongoLedgerRepository,
    *,
    action: str,
    subject: str,
    max_requests: int,
    window_seconds: int,
) -> None:
    now_epoch = int(time.time())
    window = now_epoch // window_seconds
    now = datetime.now(timezone.utc)
    repository.rate_limits.delete_many({"expires_at": {"$lte": now}})
    key = f"{_rate_key(action, subject)}:{window}"
    update = {
        "$inc": {"count": 1},
        "$setOnInsert": {"created_at": utcnow(), "expires_at": datetime.fromtimestamp((window + 2) * window_seconds, timezone.utc)},
    }
    try:
        document = repository.rate_limits.find_one_and_update(
            {"_id": key}, update, upsert=True, return_document=ReturnDocument.AFTER
        )
    except DuplicateKeyError:
        document = repository.rate_limits.find_one_and_update(
            {"_id": key}, {"$inc": {"count": 1}}, return_document=ReturnDocument.AFTER
        )
    if document["count"] > max_requests:
        raise RateLimitExceeded("Too many requests")


def record_security_event(
    repository: MongoLedgerRepository,
    *,
    action: str,
    outcome: str,
    user_id: str | None = None,
    patient_id: str | None = None,
    source_ip: str | None = None,
) -> None:
    repository.security_events.insert_one(
        {
            "event_id": str(uuid4()),
            "action": action,
            "outcome": outcome,
            "user_id": user_id,
            "patient_id": patient_id,
            "source_ip": source_ip,
            "created_at": utcnow(),
        }
    )


def login(repository: MongoLedgerRepository, *, username: str, password: str, source_ip: str) -> dict[str, Any]:
    try:
        consume_rate_limit(repository, action="login", subject=source_ip, max_requests=10, window_seconds=60)
    except RateLimitExceeded:
        record_security_event(repository, action="LOGIN_RATE_LIMIT", outcome="DENIED", source_ip=source_ip)
        raise
    repository.user_sessions.delete_many({"expires_at": {"$lte": datetime.now(timezone.utc)}})
    user = repository.users.find_one({"username": username, "active": True})
    valid = False
    if user:
        try:
            salt = base64.b64decode(user["password_salt"], validate=True)
            expected = user["password_hash"]
            valid = hmac.compare_digest(_password_hash(password, salt), expected)
        except (KeyError, ValueError):
            valid = False
    if not valid:
        record_security_event(repository, action="LOGIN", outcome="DENIED", source_ip=source_ip)
        raise AuthenticationError("Invalid username or password")
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=8)
    repository.user_sessions.insert_one(
        {
            "session_id": str(uuid4()),
            "token_hash": token_hash,
            "user_id": user["user_id"],
            "expires_at": expires_at,
            "revoked_at": None,
            "created_at": utcnow(),
        }
    )
    record_security_event(repository, action="LOGIN", outcome="ALLOWED", user_id=user["user_id"], source_ip=source_ip)
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "user": {"user_id": user["user_id"], "username": user["username"], "role": user["role"], "patient_id": user.get("patient_id")},
    }


def authenticate_session(repository: MongoLedgerRepository, raw_token: str | None) -> dict[str, Any]:
    if not raw_token:
        raise AuthenticationError("Authentication required")
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    session = repository.user_sessions.find_one({"token_hash": token_hash, "revoked_at": None, "expires_at": {"$gt": datetime.now(timezone.utc)}})
    if not session:
        raise AuthenticationError("Authentication required")
    user = repository.users.find_one({"user_id": session["user_id"], "active": True}, {"_id": 0, "password_hash": 0, "password_salt": 0})
    if not user:
        raise AuthenticationError("Authentication required")
    return user


def authorize(
    repository: MongoLedgerRepository,
    *,
    user: Mapping[str, Any],
    permission: str,
    patient_id: str | None = None,
) -> None:
    role = user.get("role")
    role_permissions = {
        "patient": {"patient:read", "records:read", "ledger:read", "audit:read", "verify", "qr:issue", "qr:revoke"},
        "doctor": {"patient:read", "patient:create", "patient:update", "patient:history", "records:read", "ledger:read", "verify", "qr:issue", "records:create", "records:amend"},
        "lab_technician": set(),
        "hospital_admin": {"patient:read", "patient:create", "patient:update", "patient:history", "records:read", "ledger:read", "audit:read", "verify", "migration:write", "qr:issue", "qr:revoke", "records:create", "records:amend"},
        "auditor": {"ledger:read", "audit:read", "verify"},
        "researcher": set(),
    }
    if role not in role_permissions or permission not in role_permissions[role]:
        record_security_event(repository, action=permission, outcome="DENIED", user_id=user.get("user_id"), patient_id=patient_id)
        raise AuthorizationError("Access denied")
    if permission in {"migration:write"}:
        return
    if permission == "qr:issue":
        return
    if patient_id is None:
        return
    if role == "patient":
        if user.get("patient_id") != patient_id:
            record_security_event(repository, action=permission, outcome="DENIED", user_id=user.get("user_id"), patient_id=patient_id)
            raise AuthorizationError("Access denied")
        return
    if role not in {"doctor", "hospital_admin"}:
        record_security_event(repository, action=permission, outcome="DENIED", user_id=user.get("user_id"), patient_id=patient_id)
        raise AuthorizationError("Access denied")


def issue_qr_token(
    repository: MongoLedgerRepository,
    *,
    patient_id: str,
    issuer: Mapping[str, Any],
    scopes: list[str],
    expires_in_minutes: int,
    max_uses: int,
    public_base_url: str,
) -> dict[str, Any]:
    if not scopes or any(scope not in QR_SCOPES for scope in scopes):
        raise ValueError("QR token contains an unsupported scope")
    if not {"patient:read", "records:read"}.issubset(scopes):
        raise ValueError("QR credentials must include the patient profile and all patient records")
    if not set(scopes).issubset({"patient:read", "records:read"}):
        raise ValueError("QR credentials can only grant patient profile and record read access")
    if expires_in_minutes < 1 or expires_in_minutes > 60 or max_uses < 1 or max_uses > 20:
        raise ValueError("QR expiry or use limit is outside the allowed range")
    repository.access_tokens.delete_many({"expires_at": {"$lte": datetime.now(timezone.utc)}})
    role = issuer.get("role")
    if role == "patient" and issuer.get("patient_id") != patient_id:
        record_security_event(repository, action="QR_ISSUE", outcome="DENIED", user_id=issuer.get("user_id"), patient_id=patient_id)
        raise AuthorizationError("Access denied")
    if role not in {"patient", "doctor", "hospital_admin"}:
        record_security_event(repository, action="QR_ISSUE", outcome="DENIED", user_id=issuer.get("user_id"), patient_id=patient_id)
        raise AuthorizationError("Access denied")
    if role not in {"patient", "doctor", "hospital_admin"}:
        record_security_event(repository, action="QR_ISSUE", outcome="DENIED", user_id=issuer.get("user_id"), patient_id=patient_id)
        raise AuthorizationError("Access denied")
    token = secrets.token_urlsafe(32)
    token_id = str(uuid4())
    repository.access_tokens.insert_one(
        {
            "token_id": token_id,
            "token_hash": hashlib.sha256(token.encode()).hexdigest(),
            "patient_id": patient_id,
            "scopes": sorted(set(scopes)),
            "access_mode": "bearer",
            "issued_by": issuer["user_id"],
            "created_at": utcnow(),
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=expires_in_minutes),
            "revoked_at": None,
            "max_uses": max_uses,
            "uses": 0,
        }
    )
    audit_patient_action(repository, patient_id=patient_id, event_type="QR_ISSUED", actor_id=issuer["user_id"])
    return {
        "token_id": token_id,
        "token": token,
        "access_url": f"{public_base_url.rstrip('/')}/access#token={quote(token)}",
        "scopes": sorted(set(scopes)),
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=expires_in_minutes),
        "max_uses": max_uses,
    }


def validate_qr_token(repository: MongoLedgerRepository, *, token: str, user: Mapping[str, Any] | None, source_ip: str) -> dict[str, Any]:
    try:
        consume_rate_limit(repository, action="qr_validate", subject=source_ip, max_requests=20, window_seconds=60)
    except RateLimitExceeded:
        record_security_event(repository, action="QR_RATE_LIMIT", outcome="DENIED", source_ip=source_ip)
        raise
    if not token or len(token) > 200:
        raise AuthenticationError("Invalid or unavailable access token")
    candidate_hash = hashlib.sha256(token.encode()).hexdigest()
    document = repository.access_tokens.find_one({"token_hash": candidate_hash})
    if not document or not hmac.compare_digest(document.get("token_hash", ""), candidate_hash):
        record_security_event(repository, action="QR_VALIDATE", outcome="DENIED", source_ip=source_ip)
        raise AuthenticationError("Invalid or unavailable access token")
    now = datetime.now(timezone.utc)
    if document.get("revoked_at") is not None or document["expires_at"] <= now or document["uses"] >= document["max_uses"]:
        record_security_event(repository, action="QR_VALIDATE", outcome="DENIED", patient_id=document["patient_id"], source_ip=source_ip)
        raise AuthenticationError("Invalid or unavailable access token")
    bearer_access = document.get("access_mode") == "bearer"
    if not bearer_access:
        if user is None:
            record_security_event(repository, action="QR_VALIDATE", outcome="DENIED", patient_id=document["patient_id"], source_ip=source_ip)
            raise AuthenticationError("Invalid or unavailable access token")
        if user.get("role") not in {"doctor", "hospital_admin"} and not (
            user.get("role") == "patient" and user.get("patient_id") == document["patient_id"]
        ):
            record_security_event(repository, action="QR_VALIDATE", outcome="DENIED", patient_id=document["patient_id"], source_ip=source_ip)
            raise AuthorizationError("Access denied")
    updated = repository.access_tokens.find_one_and_update(
        {
            "token_hash": candidate_hash,
            "revoked_at": None,
            "expires_at": {"$gt": now},
            "$expr": {"$lt": ["$uses", "$max_uses"]},
        },
        {"$inc": {"uses": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        record_security_event(repository, action="QR_VALIDATE", outcome="DENIED", patient_id=document["patient_id"], source_ip=source_ip)
        raise AuthenticationError("Invalid or unavailable access token")
    patient_id = updated["patient_id"]
    actor_id = f"QR-{updated['token_id']}" if bearer_access else user["user_id"]
    result: dict[str, Any] = {"patient_id": patient_id, "scopes": updated["scopes"]}
    if "patient:read" in updated["scopes"]:
        result["patient"] = repository.get_patient(patient_id)
        if "records:read" not in updated["scopes"]:
            audit_patient_action(repository, patient_id=patient_id, event_type="RECORD_READ", actor_id=actor_id)
    if "records:read" in updated["scopes"]:
        result["records"] = repository.get_records(patient_id)
        audit_patient_action(repository, patient_id=patient_id, event_type="RECORD_READ", actor_id=actor_id)
        verification = repository.verify_patient(patient_id)
        result["verification"] = {
            "status": verification.status.value,
            "checked_blocks": verification.checked_blocks,
            "checked_records": verification.checked_records,
        }
    elif "ledger:read" in updated["scopes"]:
        result["medical_ledger"] = repository.list_blocks(patient_id, "medical")
        audit_patient_action(repository, patient_id=patient_id, event_type="ACCESS_GRANTED", actor_id=actor_id)
    if "audit:read" in updated["scopes"]:
        result["audit_ledger"] = repository.list_blocks(patient_id, "audit")
    if "verify" in updated["scopes"]:
        audit_patient_action(repository, patient_id=patient_id, event_type="INTEGRITY_VERIFICATION", actor_id=actor_id)
        verification = repository.verify_patient(patient_id)
        result["verification"] = {"status": verification.status.value, "checked_blocks": verification.checked_blocks}
    record_security_event(repository, action="QR_VALIDATE", outcome="ALLOWED", user_id=None if bearer_access else user["user_id"], patient_id=patient_id, source_ip=source_ip)
    return result


def revoke_qr_token(repository: MongoLedgerRepository, *, patient_id: str, token_id: str, user: Mapping[str, Any]) -> bool:
    role = user.get("role")
    if role == "patient" and user.get("patient_id") != patient_id:
        raise AuthorizationError("Access denied")
    if role not in {"patient", "hospital_admin"}:
        raise AuthorizationError("Access denied")
    result = repository.access_tokens.update_one(
        {"token_id": token_id, "patient_id": patient_id, "revoked_at": None},
        {"$set": {"revoked_at": utcnow()}},
    )
    if result.modified_count:
        audit_patient_action(repository, patient_id=patient_id, event_type="QR_REVOKED", actor_id=user["user_id"])
    return result.modified_count == 1


def audit_patient_action(repository: MongoLedgerRepository, *, patient_id: str, event_type: str, actor_id: str) -> None:
    if repository.get_patient(patient_id) is None:
        return
    repository.append_event(
        patient_id=patient_id,
        ledger_type="audit",
        event_type=event_type,
        event_id=f"{event_type}-{actor_id}-{uuid4()}",
        idempotency_key=f"audit-{uuid4()}",
    )
    try:
        repository.checkpoint_patient(patient_id)
    except Exception:
        record_security_event(repository, action=event_type, outcome="AUDIT_CHECKPOINT_FAILED", user_id=actor_id, patient_id=patient_id)
        raise RuntimeError("Required audit checkpoint could not be written") from None
