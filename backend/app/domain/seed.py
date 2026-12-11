"""Deterministic fictional dataset for the local MedChain demonstration."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.repositories.mongo_ledger import MongoLedgerRepository


PATIENTS = (
    ("Aarav Mehta", "1988-04-12", "DOC-01", "HOSP-01", "routine follow-up"),
    ("Mira Iyer", "1992-09-03", "DOC-02", "HOSP-02", "blood-pressure monitoring"),
    ("Kiran Rao", "1979-02-21", "DOC-03", "HOSP-01", "respiratory follow-up"),
    ("Leela Nair", "2001-07-14", "DOC-01", "HOSP-03", "post-operative follow-up"),
    ("Dev Malhotra", "1967-11-30", "DOC-04", "HOSP-02", "anemia monitoring"),
    ("Nila Deshmukh", "1984-05-27", "DOC-02", "HOSP-03", "orthopaedic follow-up"),
    ("Rohan Banerjee", "1998-01-08", "DOC-03", "HOSP-01", "preventive care"),
    ("Tara Kulkarni", "1974-08-19", "DOC-04", "HOSP-02", "routine follow-up"),
)

DOCTORS = (
    {"doctor_id": "DOC-01", "display_name": "Dr. Asha Menon", "specialty": "Primary care", "synthetic": True},
    {"doctor_id": "DOC-02", "display_name": "Dr. Kabir Sethi", "specialty": "Family medicine", "synthetic": True},
    {"doctor_id": "DOC-03", "display_name": "Dr. Isha Reddy", "specialty": "General practice", "synthetic": True},
    {"doctor_id": "DOC-04", "display_name": "Dr. Neel Bhatia", "specialty": "Internal medicine", "synthetic": True},
)

ORGANIZATIONS = (
    {"organization_id": "HOSP-01", "display_name": "Deccan Community Clinic", "kind": "clinic", "synthetic": True},
    {"organization_id": "HOSP-02", "display_name": "Narmada City Hospital", "kind": "hospital", "synthetic": True},
    {"organization_id": "HOSP-03", "display_name": "Malabar Health Centre", "kind": "clinic", "synthetic": True},
)


def _record_set(patient_id: str, doctor_id: str, organization_id: str, scenario: str, number: int) -> list[dict[str, Any]]:
    base_month = (number * 2) % 12 + 1
    base_year = 2025
    dates = [date(base_year, base_month, 5), date(base_year, base_month, 19), date(2026, min(base_month, 6), 3), date(2026, min(base_month, 6), 17)]
    return [
        {
            "record_id": f"REC-{patient_id[-4:]}-01",
            "patient_id": patient_id,
            "record_type": "consultation",
            "occurred_at": f"{dates[0].isoformat()}T09:30:00Z",
            "provider_id": doctor_id,
            "organization_id": organization_id,
            "summary": f"Synthetic demonstration visit: {scenario}.",
            "payload": {"notes": "Synthetic illustrative data for software demonstration; not clinical guidance."},
            "version": 1,
            "status": "active",
            "synthetic": True,
        },
        {
            "record_id": f"REC-{patient_id[-4:]}-02",
            "patient_id": patient_id,
            "record_type": "lab_report",
            "occurred_at": f"{dates[1].isoformat()}T10:15:00Z",
            "provider_id": doctor_id,
            "organization_id": organization_id,
            "summary": "Illustrative laboratory report for the timeline walkthrough.",
            "payload": {"result_note": "Synthetic demonstration result; no real test result."},
            "version": 1,
            "status": "active",
            "synthetic": True,
        },
        {
            "record_id": f"REC-{patient_id[-4:]}-03",
            "patient_id": patient_id,
            "record_type": "prescription",
            "occurred_at": f"{dates[2].isoformat()}T11:00:00Z",
            "provider_id": doctor_id,
            "organization_id": organization_id,
            "summary": "Demonstration prescription record for application workflow.",
            "payload": {"items": [{"name": "Illustrative item", "instructions": "Not a real medication or treatment."}]},
            "version": 1,
            "status": "active",
            "synthetic": True,
        },
        {
            "record_id": f"REC-{patient_id[-4:]}-04",
            "patient_id": patient_id,
            "record_type": "consultation",
            "occurred_at": f"{dates[3].isoformat()}T09:45:00Z",
            "provider_id": doctor_id,
            "organization_id": organization_id,
            "summary": f"Synthetic follow-up entry for {scenario}.",
            "payload": {"notes": "Fictional follow-up note for timeline demonstration."},
            "version": 1,
            "status": "active",
            "synthetic": True,
        },
    ]


def seed_synthetic_dataset(repository: MongoLedgerRepository) -> dict[str, int]:
    """Idempotently create eight fictional patients and four records per patient."""
    for doctor in DOCTORS:
        repository.db.doctors.update_one({"doctor_id": doctor["doctor_id"]}, {"$set": doctor}, upsert=True)
    for organization in ORGANIZATIONS:
        repository.db.organizations.update_one(
            {"organization_id": organization["organization_id"]}, {"$set": organization}, upsert=True
        )

    record_count = 0
    for number, (name, birth_date, doctor_id, organization_id, scenario) in enumerate(PATIENTS, start=1):
        patient_id = f"PAT-{1000 + number}"
        repository.register_patient(
            patient_id,
            {
                "display_name": name,
                "date_of_birth": birth_date,
                "sex": "not_specified",
                "contact": {"email": f"patient{number}@example.test", "phone": f"+1-202-555-{1000 + number:04d}"},
                "allergies": ["synthetic data: none recorded"],
                "conditions": [f"synthetic scenario: {scenario}"],
                "provider_id": doctor_id,
                "organization_id": organization_id,
                "status": "active",
            },
        )
        for record in _record_set(patient_id, doctor_id, organization_id, scenario, number):
            if repository.get_record(patient_id, record["record_id"]) is None:
                repository.create_medical_record(record, idempotency_key=f"seed-{record['record_id']}")
            record_count += 1
        repository.checkpoint_patient(patient_id)
    return {"patients": len(PATIENTS), "records": record_count}
