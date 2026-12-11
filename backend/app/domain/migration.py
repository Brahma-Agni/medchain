"""Constrained, deterministic import adapters for explicitly synthetic fixtures."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping

from app.crypto.canonical import canonical_json, utcnow
from app.repositories.mongo_ledger import MongoLedgerRepository

MAX_IMPORT_BYTES = 1_000_000
ALLOWED_RECORD_TYPES = {"consultation", "diagnosis", "lab_report", "prescription", "history"}


class ImportValidationError(ValueError):
    pass


def _parse_timestamp(value: Any) -> str:
    if not isinstance(value, str):
        raise ImportValidationError("occurred_at must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ImportValidationError("occurred_at must be an ISO-8601 string") from None
    if parsed.tzinfo is None:
        raise ImportValidationError("occurred_at must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _normalize_record(row: Mapping[str, Any], *, import_id: str, source_system: str, imported_by: str) -> dict[str, Any]:
    record_id = row.get("record_id")
    patient_id = row.get("patient_id")
    record_type = str(row.get("record_type", "")).strip().lower()
    if not isinstance(record_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", record_id):
        raise ImportValidationError("record_id is missing or invalid")
    if row.get("_unexpected_columns"):
        raise ImportValidationError("CSV row contains unexpected columns")
    if not isinstance(patient_id, str) or not re.fullmatch(r"PAT-[0-9]{4}", patient_id):
        raise ImportValidationError("patient_id must identify a seeded synthetic patient")
    if record_type not in ALLOWED_RECORD_TYPES:
        raise ImportValidationError("record_type is unsupported")
    summary = row.get("summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 2000:
        raise ImportValidationError("summary is required and must be at most 2000 characters")
    payload = row.get("payload", {})
    if isinstance(payload, str):
        try:
            payload = json.loads(payload) if payload else {}
        except json.JSONDecodeError:
            raise ImportValidationError("payload must contain valid JSON") from None
    if not isinstance(payload, dict):
        raise ImportValidationError("payload must be a JSON object")
    normalized: dict[str, Any] = {
        "record_id": record_id,
        "patient_id": patient_id,
        "record_type": record_type,
        "occurred_at": _parse_timestamp(row.get("occurred_at")),
        "summary": summary.strip(),
        "payload": payload,
        "version": 1,
        "status": "active",
        "synthetic": True,
        "provenance": {
            "import_id": import_id,
            "source_system": source_system,
            "source_record_id": str(row.get("source_record_id") or record_id)[:120],
            "imported_by": imported_by,
        },
    }
    for field in ("provider_id", "organization_id"):
        value = row.get(field)
        if value:
            normalized[field] = str(value)[:80]
    return normalized


def parse_csv(content: str) -> list[dict[str, Any]]:
    try:
        reader = csv.DictReader(io.StringIO(content), strict=True)
        required = {"record_id", "patient_id", "record_type", "occurred_at", "summary"}
        if reader.fieldnames is None or not required.issubset(set(reader.fieldnames)):
            raise ImportValidationError("CSV header is missing required columns")
        rows = []
        for row in reader:
            normalized = dict(row)
            if None in normalized:
                normalized["_unexpected_columns"] = True
            rows.append(normalized)
        return rows
    except csv.Error:
        raise ImportValidationError("CSV content is malformed") from None


def parse_json(content: str) -> list[dict[str, Any]]:
    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        raise ImportValidationError("JSON content is malformed") from None
    rows = value.get("records") if isinstance(value, dict) else value
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ImportValidationError("JSON must be a list of records or an object with a records list")
    return rows


def parse_fhir_bundle(content: str) -> list[dict[str, Any]]:
    try:
        bundle = json.loads(content)
    except json.JSONDecodeError:
        raise ImportValidationError("FHIR-shaped JSON is malformed") from None
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle" or not isinstance(bundle.get("entry"), list):
        raise ImportValidationError("FHIR-shaped import must be a Bundle with entry resources")
    type_map = {"Encounter": "consultation", "Observation": "lab_report", "MedicationRequest": "prescription"}
    rows: list[dict[str, Any]] = []
    for entry in bundle["entry"]:
        resource = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(resource, dict) or resource.get("resourceType") not in type_map:
            raise ImportValidationError("FHIR Bundle contains an unsupported resource")
        reference = (resource.get("subject") or {}).get("reference", "")
        patient_id = reference.removeprefix("Patient/") if isinstance(reference, str) else ""
        occurred_at = (
            resource.get("effectiveDateTime")
            or resource.get("authoredOn")
            or resource.get("period", {}).get("start")
            or resource.get("date")
        )
        coded = resource.get("code") or resource.get("type") or {}
        summary = coded.get("text") if isinstance(coded, dict) else None
        resource_id = resource.get("id")
        if not resource_id:
            resource_id = hashlib.sha256(canonical_json(resource)).hexdigest()[:24]
        rows.append(
            {
                "record_id": f"FHIR-{resource_id}",
                "source_record_id": str(resource_id),
                "patient_id": patient_id,
                "record_type": type_map[resource["resourceType"]],
                "occurred_at": occurred_at,
                "summary": summary or f"Synthetic FHIR-shaped {resource['resourceType']} resource.",
                "payload": {"resource_type": resource["resourceType"], "resource": resource},
            }
        )
    return rows


def import_synthetic_records(
    repository: MongoLedgerRepository,
    *,
    source_type: str,
    source_system: str,
    content: str,
    declared_synthetic: bool,
    imported_by: str,
) -> dict[str, Any]:
    if not declared_synthetic:
        raise ImportValidationError("only explicitly synthetic demo imports are accepted")
    if not source_system or len(source_system) > 120:
        raise ImportValidationError("source_system is required and must be at most 120 characters")
    if len(content.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ImportValidationError("import content exceeds the 1 MB limit")
    parser = {"csv": parse_csv, "json": parse_json, "fhir": parse_fhir_bundle}.get(source_type)
    if parser is None:
        raise ImportValidationError("unsupported import format")
    source_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    import_id = "IMP-" + hashlib.sha256(f"{source_type}\0{source_system}\0{source_hash}".encode()).hexdigest()[:32]
    previous = repository.legacy_imports.find_one({"import_id": import_id}, {"_id": 0})
    if previous:
        return previous
    rows = parser(content)
    report: dict[str, Any] = {
        "import_id": import_id,
        "source_type": source_type,
        "source_system": source_system,
        "source_sha256": source_hash,
        "synthetic": True,
        "status": "complete",
        "received": len(rows),
        "imported": 0,
        "duplicates": 0,
        "rejected": 0,
        "issues": [],
        "created_at": utcnow(),
    }
    seen: set[tuple[str, str]] = set()
    for row_number, row in enumerate(rows, start=1):
        try:
            record = _normalize_record(row, import_id=import_id, source_system=source_system, imported_by=imported_by)
            identity = (record["patient_id"], record["record_id"])
            if identity in seen or repository.records.find_one({"patient_id": identity[0], "record_id": identity[1]}, {"_id": 1}):
                report["duplicates"] += 1
                continue
            if repository.get_patient(record["patient_id"]) is None:
                raise ImportValidationError("patient is not in the seeded synthetic dataset")
            repository.create_medical_record(
                record,
                idempotency_key=f"{import_id}-{record['record_id']}",
                medical_event_type="LEGACY_RECORD_IMPORTED",
                audit_event_type="LEGACY_IMPORT",
                actor_id=imported_by,
            )
            seen.add(identity)
            report["imported"] += 1
        except ImportValidationError as error:
            report["rejected"] += 1
            report["issues"].append({"row": row_number, "code": "invalid_row", "message": str(error)})
        except Exception:
            report["rejected"] += 1
            report["issues"].append({"row": row_number, "code": "write_failed", "message": "Record could not be imported"})
    if report["rejected"]:
        report["status"] = "partial" if report["imported"] or report["duplicates"] else "rejected"
    repository.legacy_imports.insert_one(dict(report))
    for patient_id, _record_id in seen:
        try:
            repository.checkpoint_patient(patient_id)
        except Exception:
            # The import summary remains explicit; verification reports an incomplete checkpoint when needed.
            report["status"] = "partial"
            report["issues"].append({"code": "checkpoint_failed", "message": "External checkpoint could not be refreshed"})
    repository.legacy_imports.replace_one({"import_id": import_id}, dict(report))
    return report
