"""Synthetic-only CSV and JSON patient import with preview and resumable idempotence."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date
from typing import Any, Mapping
from uuid import uuid4

from app.crypto.canonical import utcnow
from app.repositories.mongo_ledger import MongoLedgerRepository, PatientAlreadyExists

MAX_PATIENT_IMPORT_BYTES = 1_000_000
PATIENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class PatientImportError(ValueError):
    pass


def _array(value: Any, field: str) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value) if value.lstrip().startswith("[") else [part.strip() for part in value.split(";")]
        except json.JSONDecodeError:
            raise PatientImportError(f"{field} must be a JSON array or semicolon-separated list") from None
        value = parsed
    if not isinstance(value, list) or len(value) > 50 or any(not isinstance(item, str) for item in value):
        raise PatientImportError(f"{field} must be a list of at most 50 text values")
    cleaned = [item.strip() for item in value]
    if any(not item or len(item) > 240 for item in cleaned):
        raise PatientImportError(f"{field} entries must contain 1-240 characters")
    return cleaned


def parse_rows(source_format: str, content: str) -> list[dict[str, Any]]:
    if len(content.encode("utf-8")) > MAX_PATIENT_IMPORT_BYTES:
        raise PatientImportError("Patient import file exceeds the 1 MB limit")
    if source_format == "csv":
        try:
            reader = csv.DictReader(io.StringIO(content, newline=""), strict=True)
            if reader.fieldnames is None:
                raise PatientImportError("CSV header is missing")
            rows: list[dict[str, Any]] = []
            for row in reader:
                if None in row:
                    row["_unexpected_columns"] = True
                rows.append(dict(row))
            return rows
        except csv.Error:
            raise PatientImportError("CSV content is malformed") from None
    if source_format == "json":
        try:
            value = json.loads(content)
        except json.JSONDecodeError:
            raise PatientImportError("JSON content is malformed") from None
        rows = value.get("patients") if isinstance(value, dict) else value
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise PatientImportError("JSON must be a patient list or an object with a patients list")
        return rows
    raise PatientImportError("Supported patient import formats are CSV and JSON")


def _normalize(row: Mapping[str, Any]) -> dict[str, Any]:
    if row.get("_unexpected_columns"):
        raise PatientImportError("CSV row contains extra columns")
    synthetic = row.get("synthetic", True)
    if isinstance(synthetic, str):
        synthetic = synthetic.strip().lower() == "true"
    if synthetic is not True:
        raise PatientImportError("Only synthetic patients can be imported")
    patient_id = row.get("patient_id")
    if not isinstance(patient_id, str) or not PATIENT_ID_RE.fullmatch(patient_id.strip()):
        raise PatientImportError("patient_id is required and must be 1-64 URL-safe characters")
    patient_id = patient_id.strip()
    display_name = row.get("display_name")
    if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 120:
        raise PatientImportError("display_name is required and must be at most 120 characters")
    patient: dict[str, Any] = {"patient_id": patient_id, "display_name": display_name.strip(), "synthetic": True}
    for field in ("date_of_birth", "sex", "provider_id", "organization_id", "status"):
        value = row.get(field)
        if value not in (None, ""):
            if not isinstance(value, str) or len(value.strip()) > 120:
                raise PatientImportError(f"{field} must be at most 120 characters")
            patient[field] = value.strip()
    if patient.get("date_of_birth"):
        try:
            date.fromisoformat(patient["date_of_birth"])
        except ValueError:
            raise PatientImportError("date_of_birth must use YYYY-MM-DD") from None
    patient["allergies"] = _array(row.get("allergies"), "allergies")
    patient["conditions"] = _array(row.get("conditions"), "conditions")
    return patient


def preview_patient_import(
    repository: MongoLedgerRepository, *, source_format: str, content: str
) -> dict[str, Any]:
    raw_rows = parse_rows(source_format, content)
    existing_ids = {
        item["patient_id"]
        for item in repository.patients.find({"synthetic": True}, {"patient_id": 1, "_id": 0})
    }
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    accepted = duplicates = rejected = 0
    for row_number, raw in enumerate(raw_rows, start=1):
        patient_id = raw.get("patient_id") if isinstance(raw.get("patient_id"), str) else None
        try:
            patient = _normalize(raw)
            patient_id = patient["patient_id"]
            if patient_id in seen or patient_id in existing_ids:
                duplicates += 1
                rows.append({"row": row_number, "patient_id": patient_id, "status": "duplicate"})
            else:
                seen.add(patient_id)
                accepted += 1
                rows.append({"row": row_number, "patient_id": patient_id, "status": "valid", "patient": patient})
        except PatientImportError as error:
            rejected += 1
            rows.append({"row": row_number, "patient_id": patient_id, "status": "rejected", "error": str(error)})
    return {"received": len(raw_rows), "accepted": accepted, "duplicates": duplicates,
            "rejected": rejected, "rows": rows}


def import_patients(
    repository: MongoLedgerRepository,
    *,
    source_format: str,
    content: str,
    source_system: str,
    imported_by: str,
    idempotency_key: str,
) -> dict[str, Any]:
    if not source_system.strip() or len(source_system) > 120:
        raise PatientImportError("source_system is required and must be at most 120 characters")
    key_hash = repository.encryption_keyring.commitment({"source": source_format, "idempotency_key": idempotency_key})
    previous = repository.patient_import_jobs.find_one({"idempotency_key": key_hash}, {"_id": 0})
    if previous and previous.get("report"):
        return previous["report"]
    job_id = str(uuid4())
    repository.patient_import_jobs.update_one(
        {"idempotency_key": key_hash},
        {"$setOnInsert": {"job_id": job_id, "idempotency_key": key_hash, "status": "processing",
                           "source_format": source_format, "source_system": source_system,
                           "created_by": imported_by, "created_at": utcnow()}},
        upsert=True,
    )
    job = repository.patient_import_jobs.find_one({"idempotency_key": key_hash})
    if job and job.get("report"):
        return job["report"]
    report = preview_patient_import(repository, source_format=source_format, content=content)
    results: list[dict[str, Any]] = []
    for row in report["rows"]:
        if row["status"] != "valid":
            if row.get("patient_id") and repository.get_patient(row["patient_id"]):
                event_type = "PATIENT_IMPORT_DUPLICATE" if row["status"] == "duplicate" else "PATIENT_IMPORT_ROW_REJECTED"
                repository.append_event(
                    patient_id=row["patient_id"], ledger_type="audit", event_type=event_type,
                    event_id=f"IMPORT-{job_id}-{row['row']}",
                    idempotency_key=f"patient-import-row:{job_id}:{row['row']}",
                )
                repository.checkpoint_patient(row["patient_id"])
            results.append({key: value for key, value in row.items() if key != "patient"})
            continue
        patient = row["patient"]
        try:
            repository.register_patient(patient["patient_id"], patient, allow_existing=False)
            repository.append_event(
                patient_id=patient["patient_id"], ledger_type="audit", event_type="PATIENT_IMPORTED",
                event_id=f"IMPORT-{job_id}-{patient['patient_id']}",
                idempotency_key=f"patient-import:{job_id}:{patient['patient_id']}",
            )
            repository.checkpoint_patient(patient["patient_id"])
            results.append({"row": row["row"], "patient_id": patient["patient_id"], "status": "imported"})
        except PatientAlreadyExists:
            results.append({"row": row["row"], "patient_id": patient["patient_id"], "status": "duplicate"})
        except Exception as error:
            results.append({"row": row["row"], "patient_id": patient["patient_id"],
                            "status": "rejected", "error": f"Patient could not be saved ({type(error).__name__})"})
    imported = sum(item["status"] == "imported" for item in results)
    duplicates = sum(item["status"] == "duplicate" for item in results)
    rejected = sum(item["status"] == "rejected" for item in results)
    final = {"job_id": job["job_id"] if job else job_id, "status": "complete" if rejected == 0 else "partial",
             "received": report["received"], "imported": imported, "duplicates": duplicates,
             "rejected": rejected, "rows": results}
    repository.patient_import_jobs.update_one(
        {"idempotency_key": key_hash}, {"$set": {"status": final["status"], "report": final, "completed_at": utcnow()}}
    )
    return final
