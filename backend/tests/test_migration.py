import json

import pytest

from app.domain.ledgers.verification import VerificationStatus
from app.domain.migration import ImportValidationError, import_synthetic_records


def test_csv_migration_validates_deduplicates_and_appends_provenance(mongo_repo):
    mongo_repo.register_patient("PAT-8101")
    csv_content = "record_id,patient_id,record_type,occurred_at,summary,payload\n"
    csv_content += 'OLD-1,PAT-8101,consultation,2026-01-15T09:30:00Z,"Synthetic visit",{"note":"fictional"}\n'
    csv_content += 'OLD-1,PAT-8101,consultation,2026-01-15T09:30:00Z,"Synthetic visit",{"note":"fictional"}\n'
    csv_content += 'BAD-1,PAT-8101,unsupported,not-a-date,"Bad row",{}\n'

    report = import_synthetic_records(
        mongo_repo,
        source_type="csv",
        source_system="synthetic-fixture-v1",
        content=csv_content,
        declared_synthetic=True,
        imported_by="test-admin",
    )
    assert report["status"] == "partial"
    assert (report["received"], report["imported"], report["duplicates"], report["rejected"]) == (3, 1, 1, 1)
    record = next(record for record in mongo_repo.get_records("PAT-8101") if record["record_id"] == "OLD-1")
    assert record["synthetic"] is True
    assert record["provenance"]["import_id"] == report["import_id"]
    assert mongo_repo.list_blocks("PAT-8101", "medical")[-1]["event_type"] == "LEGACY_RECORD_IMPORTED"
    assert mongo_repo.list_blocks("PAT-8101", "audit")[-1]["event_type"] == "LEGACY_IMPORT"
    assert mongo_repo.verify_patient("PAT-8101").status == VerificationStatus.VALID
    assert import_synthetic_records(
        mongo_repo,
        source_type="csv",
        source_system="synthetic-fixture-v1",
        content=csv_content,
        declared_synthetic=True,
        imported_by="test-admin",
    ) == report


def test_json_and_constrained_fhir_imports(mongo_repo):
    mongo_repo.register_patient("PAT-8102")
    report = import_synthetic_records(
        mongo_repo,
        source_type="json",
        source_system="legacy-demo",
        content=json.dumps({"records": [{
            "record_id": "JSON-1", "patient_id": "PAT-8102", "record_type": "history",
            "occurred_at": "2026-02-01T12:00:00Z", "summary": "Fictional history", "payload": {"sample": True},
        }]}),
        declared_synthetic=True,
        imported_by="test-admin",
    )
    assert report["imported"] == 1

    fhir = {
        "resourceType": "Bundle",
        "entry": [{"resource": {
            "resourceType": "Observation", "id": "OBS-1", "subject": {"reference": "Patient/PAT-8102"},
            "effectiveDateTime": "2026-02-03T12:00:00Z", "code": {"text": "Synthetic sample observation"},
        }}],
    }
    fhir_report = import_synthetic_records(
        mongo_repo,
        source_type="fhir",
        source_system="fhir-demo",
        content=json.dumps(fhir),
        declared_synthetic=True,
        imported_by="test-admin",
    )
    assert fhir_report["imported"] == 1
    assert mongo_repo.verify_patient("PAT-8102").status == VerificationStatus.VALID


def test_migration_rejects_non_synthetic_and_bad_source_content(mongo_repo):
    with pytest.raises(ImportValidationError, match="synthetic"):
        import_synthetic_records(
            mongo_repo,
            source_type="json",
            source_system="fixture",
            content="[]",
            declared_synthetic=False,
            imported_by="test-admin",
        )
    with pytest.raises(ImportValidationError, match="malformed"):
        import_synthetic_records(
            mongo_repo,
            source_type="json",
            source_system="fixture",
            content="{bad",
            declared_synthetic=True,
            imported_by="test-admin",
        )
