from fastapi.testclient import TestClient

from app.api import _repository, current_user
from app.domain.ledgers.verification import VerificationStatus
from app.main import app


ADMIN = {"user_id": "USR-ADMIN-TEST", "username": "admin-demo", "role": "hospital_admin"}


def test_patient_create_read_update_and_version_history(mongo_repo):
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: ADMIN
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/patients", json={
                "patient_id": "PAT-9201", "display_name": "Anaya Sharma", "date_of_birth": "1990-06-18",
                "conditions": ["fictional follow-up"], "allergies": ["None recorded"], "synthetic": True,
            })
            assert created.status_code == 201
            assert created.json()["patient_id"] == "PAT-9201"
            assert created.json()["profile_version"] == 1
            duplicate = client.post("/api/v1/patients", json={
                "patient_id": "PAT-9201", "display_name": "Anaya Sharma", "synthetic": True,
            })
            assert duplicate.status_code == 409
            missing_name = client.post("/api/v1/patients", json={"patient_id": "PAT-9207", "synthetic": True})
            assert missing_name.status_code == 422

            raw = mongo_repo.patients.find_one({"patient_id": "PAT-9201"})
            assert "Anaya Sharma" not in str(raw)
            assert mongo_repo.verify_patient("PAT-9201").status == VerificationStatus.VALID

            record_payload = {"synthetic": True, "record_type": "consultation",
                              "occurred_at": "2026-05-10T09:00:00Z", "summary": "Fictional consultation",
                              "notes": "Fictional initial note"}
            first_record = client.post("/api/v1/patients/PAT-9201/records", json=record_payload)
            assert first_record.status_code == 201
            first_id = first_record.json()["record_id"]
            amended = client.post(f"/api/v1/patients/PAT-9201/records/{first_id}/amend", json={
                **record_payload, "summary": "Fictional amended consultation", "notes": "Fictional amended note",
            })
            assert amended.status_code == 201
            timeline = client.get("/api/v1/patients/PAT-9201/timeline")
            timeline_rows = timeline.json()["items"]
            assert len(timeline_rows) == 2
            assert {item["summary"] for item in timeline_rows} == {
                "Fictional consultation", "Fictional amended consultation"
            }
            assert amended.json()["version"] == 2
            assert amended.json()["supersedes_record_id"] == first_id
            raw_record = mongo_repo.records.find_one({"record_id": first_id})
            assert "Fictional consultation" not in str(raw_record)
            assert mongo_repo.verify_patient("PAT-9201").status == VerificationStatus.VALID

            edited = client.put("/api/v1/patients/PAT-9201", json={"display_name": "Anaya Sharma Iyer"})
            assert edited.status_code == 200
            assert edited.json()["profile_version"] == 2
            read = client.get("/api/v1/patients/PAT-9201")
            assert read.status_code == 200
            assert read.json()["display_name"] == "Anaya Sharma Iyer"
            history = client.get("/api/v1/patients/PAT-9201/versions")
            assert [item["profile"]["display_name"] for item in history.json()["items"]] == [
                "Anaya Sharma", "Anaya Sharma Iyer"
            ]
            assert mongo_repo.verify_patient("PAT-9201").status == VerificationStatus.VALID
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)


def test_bulk_patient_import_preview_mixed_rows_and_retries_are_idempotent(mongo_repo):
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: ADMIN
    content = (
        '[{"patient_id":"PAT-9202","display_name":"Riya Nair","conditions":["fictional visit"]},'
        '{"patient_id":"PAT-9202","display_name":"Duplicate Riya Nair"},'
        '{"patient_id":"PAT-9203","display_name":""}]'
    )
    request = {"source_format": "json", "source_system": "Fictional clinic export", "synthetic": True,
               "content": content, "idempotency_key": "patient-import-test-9202"}
    try:
        with TestClient(app) as client:
            preview = client.post("/api/v1/patients/import/preview", json=request)
            assert preview.status_code == 200
            assert (preview.json()["accepted"], preview.json()["duplicates"], preview.json()["rejected"]) == (1, 1, 1)
            imported = client.post("/api/v1/patients/import", json=request)
            assert imported.status_code == 200
            report = imported.json()
            assert (report["imported"], report["duplicates"], report["rejected"]) == (1, 1, 1)
            retry = client.post("/api/v1/patients/import", json=request)
            assert retry.status_code == 200
            assert retry.json() == report
            assert mongo_repo.patients.count_documents({"patient_id": "PAT-9202"}) == 1
            assert "Riya Nair" not in str(mongo_repo.patients.find_one({"patient_id": "PAT-9202"}))
            assert mongo_repo.verify_patient("PAT-9202").status == VerificationStatus.VALID
            job = client.get(f"/api/v1/patients/imports/{report['job_id']}")
            assert job.status_code == 200
            assert job.json()["report"] == report
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)


def test_patient_create_and_import_reject_non_synthetic_data(mongo_repo):
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: ADMIN
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/patients", json={"display_name": "Not Synthetic", "synthetic": False})
            assert created.status_code == 422
            imported = client.post("/api/v1/patients/import", json={
                "source_format": "csv", "source_system": "Fictional intake", "synthetic": False,
                "content": "patient_id,display_name\nPAT-9204,Kavya Rao",
            })
            assert imported.status_code == 422
            assert mongo_repo.patients.count_documents({}) == 0
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)


def test_csv_patient_import_creates_multiple_profiles_and_rejects_malformed_csv(mongo_repo):
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: ADMIN
    try:
        with TestClient(app) as client:
            content = (
                "patient_id,display_name,date_of_birth,conditions,allergies,synthetic\n"
                "PAT-9205,Diya Iyer,1994-02-13,Fictional review,None recorded,true\n"
                "PAT-9206,Vikram Nair,1987-08-22,Fictional visit,None recorded,true\n"
            )
            request = {"source_format": "csv", "source_system": "Fictional hospital export",
                       "synthetic": True, "content": content, "idempotency_key": "csv-import-9205"}
            response = client.post("/api/v1/patients/import", json=request)
            assert response.status_code == 200
            assert response.json()["imported"] == 2
            assert response.json()["status"] == "complete"
            assert mongo_repo.verify_patient("PAT-9205").status == VerificationStatus.VALID
            malformed = client.post("/api/v1/patients/import/preview", json={
                **request, "content": 'patient_id,display_name\nPAT-9207,"broken',
            })
            assert malformed.status_code == 422
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)
