import json

from fastapi.testclient import TestClient

from app.api import _repository, current_user
from app.domain.ledgers.verification import VerificationStatus
from app.domain.seed import seed_synthetic_dataset
from app.domain.security import ensure_demo_users, issue_qr_token, login, validate_qr_token
from app.main import app


def test_synthetic_seed_is_repeatable_and_all_patients_verify(mongo_repo):
    first = seed_synthetic_dataset(mongo_repo)
    second = seed_synthetic_dataset(mongo_repo)

    assert first == second == {"patients": 8, "records": 32}
    assert mongo_repo.db.doctors.count_documents({"synthetic": True}) == 4
    assert mongo_repo.db.organizations.count_documents({"synthetic": True}) == 3
    patients = mongo_repo.list_patients(limit=20)
    assert [patient["patient_id"] for patient in patients] == [f"PAT-{number}" for number in range(1001, 1009)]
    for patient in patients:
        patient_id = patient["patient_id"]
        assert patient["synthetic"] is True
        assert len(mongo_repo.get_records(patient_id)) == 4
        assert len(mongo_repo.list_blocks(patient_id, "medical")) == 5
        assert len(mongo_repo.list_blocks(patient_id, "audit")) == 5
        assert mongo_repo.verify_patient(patient_id).status == VerificationStatus.VALID


def test_patient_timeline_api_is_scoped_sorted_and_filterable(mongo_repo):
    seed_synthetic_dataset(mongo_repo)
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: {
        "user_id": "test-patient", "role": "patient", "patient_id": "PAT-1001"
    }
    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/patients/PAT-1001/timeline")
            assert response.status_code == 200
            timeline = response.json()["items"]
            assert len(timeline) == 4
            assert all(record["patient_id"] == "PAT-1001" for record in timeline)
            assert [record["occurred_at"] for record in timeline] == sorted(record["occurred_at"] for record in timeline)

            filtered = client.get("/api/v1/patients/PAT-1001/records?record_type=lab_report")
            assert filtered.status_code == 200
            assert len(filtered.json()["items"]) == 1
            assert filtered.json()["items"][0]["patient_id"] == "PAT-1001"

            missing = client.get("/api/v1/patients/PAT-9999/records")
            assert missing.status_code == 404
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)


def test_qr_retrieval_is_patient_scoped_for_all_eight_synthetic_patients(mongo_repo):
    seed_synthetic_dataset(mongo_repo)
    users = {
        f"patient-{number}": {
            "password": "synthetic-demo-password",
            "role": "patient",
            "patient_id": f"PAT-{number}",
        }
        for number in range(1001, 1009)
    }
    ensure_demo_users(mongo_repo, json.dumps(users))
    seen_tokens = set()
    for number in range(1001, 1009):
        patient_id = f"PAT-{number}"
        session = login(
            mongo_repo,
            username=f"patient-{number}",
            password="synthetic-demo-password",
            source_ip=f"127.0.0.{number - 1000}",
        )
        grant = issue_qr_token(
            mongo_repo,
            patient_id=patient_id,
            issuer=session["user"],
            scopes=["patient:read", "records:read", "verify"],
            expires_in_minutes=15,
            max_uses=1,
            public_base_url="http://localhost:5173",
        )
        assert grant["token"] not in seen_tokens
        seen_tokens.add(grant["token"])
        result = validate_qr_token(mongo_repo, token=grant["token"], user=session["user"], source_ip="127.0.0.1")
        assert result["patient_id"] == patient_id
        assert result["patient"]["patient_id"] == patient_id
        assert len(result["records"]) == 4
        assert all(record["patient_id"] == patient_id for record in result["records"])
        assert result["verification"]["status"] == "VALID"
    assert len(seen_tokens) == 8


def test_patient_can_view_own_qr_metadata_without_consent(mongo_repo):
    seed_synthetic_dataset(mongo_repo)
    ensure_demo_users(
        mongo_repo,
        json.dumps({"patient-demo": {"password": "synthetic-demo-password", "role": "patient", "patient_id": "PAT-1001"}}),
    )
    session = login(mongo_repo, username="patient-demo", password="synthetic-demo-password", source_ip="127.0.0.1")
    grant = issue_qr_token(
        mongo_repo,
        patient_id="PAT-1001",
        issuer=session["user"],
        scopes=["patient:read", "records:read"],
        expires_in_minutes=15,
        max_uses=1,
        public_base_url="http://localhost:5173",
    )
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: session["user"]
    try:
        with TestClient(app) as client:
            credentials = client.get("/api/v1/patients/PAT-1001/qr")
            denied = client.get("/api/v1/patients/PAT-1002/qr")
            assert credentials.status_code == 200
            token_metadata = credentials.json()["items"][0]
            assert token_metadata["token_id"] == grant["token_id"]
            assert "token_hash" not in token_metadata
            assert denied.status_code == 404
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)


def test_admin_demo_tamper_is_reversible_and_integrity_check_detects_it(mongo_repo):
    seed_synthetic_dataset(mongo_repo)
    app.dependency_overrides[_repository] = lambda: mongo_repo
    app.dependency_overrides[current_user] = lambda: {"user_id": "admin-test", "role": "hospital_admin"}
    try:
        with TestClient(app) as client:
            altered = client.post(
                "/api/v1/demo/patients/PAT-1001/tamper", json={"record_id": "REC-1001-01"}
            )
            assert altered.status_code == 200
            assert altered.json()["verification"]["status"] == "INVALID"
            conflict = client.post(
                "/api/v1/demo/patients/PAT-1001/tamper", json={"record_id": "REC-1001-01"}
            )
            assert conflict.status_code == 409
            restored = client.post(
                "/api/v1/demo/patients/PAT-1001/tamper/reset", json={"record_id": "REC-1001-01"}
            )
            assert restored.status_code == 200
            assert restored.json()["restored"] is True
            assert restored.json()["verification"]["status"] == "VALID"
    finally:
        app.dependency_overrides.pop(_repository, None)
        app.dependency_overrides.pop(current_user, None)
