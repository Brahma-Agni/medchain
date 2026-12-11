import pytest

from app.domain.security import (
    AuthenticationError,
    AuthorizationError,
    RateLimitExceeded,
    authenticate_session,
    authorize,
    consume_rate_limit,
    ensure_demo_users,
    issue_qr_token,
    login,
    revoke_qr_token,
    validate_qr_token,
)
from app.api import _repository
from app.main import app
from fastapi.testclient import TestClient


DEMO_USERS = (
    '{"patient-demo":{"password":"patient-demo-password","role":"patient","patient_id":"PAT-9101"},'
    '"doctor-demo":{"password":"doctor-demo-password","role":"doctor"},'
    '"auditor-demo":{"password":"auditor-demo-password","role":"auditor"}}'
)


def _user(repository, username):
    return repository.users.find_one({"username": username}, {"_id": 0, "password_hash": 0, "password_salt": 0})


def test_login_stores_only_password_hash_and_session_token_hash(mongo_repo):
    ensure_demo_users(mongo_repo, DEMO_USERS)
    issued = login(mongo_repo, username="patient-demo", password="patient-demo-password", source_ip="127.0.0.1")
    assert "access_token" in issued
    assert "password" not in issued["user"]
    session = mongo_repo.user_sessions.find_one({"user_id": issued["user"]["user_id"]})
    assert session["token_hash"] != issued["access_token"]
    assert authenticate_session(mongo_repo, issued["access_token"])["role"] == "patient"
    with pytest.raises(AuthenticationError):
        login(mongo_repo, username="patient-demo", password="wrong-password", source_ip="127.0.0.2")
    assert mongo_repo.security_events.count_documents({"action": "LOGIN", "outcome": "DENIED"}) == 1


def test_patient_scope_role_access_and_qr_token_lifecycle(mongo_repo):
    mongo_repo.register_patient("PAT-9101", {"display_name": "Synthetic Patient"})
    mongo_repo.register_patient("PAT-9102", {"display_name": "Other Synthetic Patient"})
    ensure_demo_users(mongo_repo, DEMO_USERS)
    patient = _user(mongo_repo, "patient-demo")
    doctor = _user(mongo_repo, "doctor-demo")
    with pytest.raises(AuthorizationError):
        authorize(mongo_repo, user=patient, permission="records:read", patient_id="PAT-9102")
    authorize(mongo_repo, user=doctor, permission="records:read", patient_id="PAT-9101")
    auditor = _user(mongo_repo, "auditor-demo")
    with pytest.raises(AuthorizationError):
        authorize(mongo_repo, user=auditor, permission="records:read", patient_id="PAT-9101")
    assert mongo_repo.security_events.count_documents({"outcome": "DENIED"}) >= 2

    qr = issue_qr_token(
        mongo_repo,
        patient_id="PAT-9101",
        issuer=doctor,
        scopes=["patient:read", "records:read"],
        expires_in_minutes=15,
        max_uses=1,
        public_base_url="http://localhost:5173",
    )
    stored = mongo_repo.access_tokens.find_one({"token_id": qr["token_id"]})
    assert stored["token_hash"] != qr["token"]
    assert "PAT-9101" not in qr["access_url"]
    assert "#token=" in qr["access_url"]
    result = validate_qr_token(mongo_repo, token=qr["token"], user=doctor, source_ip="127.0.0.3")
    assert result["patient_id"] == "PAT-9101"
    with pytest.raises(AuthenticationError):
        validate_qr_token(mongo_repo, token=qr["token"], user=doctor, source_ip="127.0.0.3")


def test_revoked_and_expired_qr_tokens_are_rejected(mongo_repo):
    mongo_repo.register_patient("PAT-9101", {"display_name": "Synthetic Patient"})
    ensure_demo_users(mongo_repo, DEMO_USERS)
    patient = _user(mongo_repo, "patient-demo")
    issued = issue_qr_token(
        mongo_repo,
        patient_id="PAT-9101",
        issuer=patient,
        scopes=["patient:read", "records:read"],
        expires_in_minutes=15,
        max_uses=3,
        public_base_url="http://localhost:5173",
    )
    assert revoke_qr_token(mongo_repo, patient_id="PAT-9101", token_id=issued["token_id"], user=patient)
    with pytest.raises(AuthenticationError):
        validate_qr_token(mongo_repo, token=issued["token"], user=patient, source_ip="127.0.0.4")

    second = issue_qr_token(
        mongo_repo,
        patient_id="PAT-9101",
        issuer=patient,
        scopes=["patient:read", "records:read"],
        expires_in_minutes=15,
        max_uses=3,
        public_base_url="http://localhost:5173",
    )
    mongo_repo.access_tokens.update_one({"token_id": second["token_id"]}, {"$set": {"expires_at": mongo_repo.access_tokens.find_one({"token_id": second["token_id"]})["created_at"]}})
    with pytest.raises(AuthenticationError):
        validate_qr_token(mongo_repo, token=second["token"], user=patient, source_ip="127.0.0.5")
    assert mongo_repo.security_events.count_documents({"action": "QR_VALIDATE", "outcome": "DENIED"}) == 2


def test_login_rate_limit_is_persisted_and_enforced(mongo_repo):
    for _ in range(10):
        consume_rate_limit(mongo_repo, action="test-login", subject="127.0.0.10", max_requests=10, window_seconds=60)
    with pytest.raises(RateLimitExceeded):
        consume_rate_limit(mongo_repo, action="test-login", subject="127.0.0.10", max_requests=10, window_seconds=60)


def test_http_routes_require_auth_and_enforce_patient_scope(mongo_repo):
    mongo_repo.register_patient("PAT-9101", {"display_name": "Synthetic Patient"})
    mongo_repo.register_patient("PAT-9102", {"display_name": "Other Synthetic Patient"})
    ensure_demo_users(mongo_repo, DEMO_USERS)
    app.dependency_overrides[_repository] = lambda: mongo_repo
    try:
        with TestClient(app) as client:
            anonymous = client.get("/api/v1/patients/PAT-9101")
            assert anonymous.status_code == 401
            signed_in = client.post(
                "/api/v1/auth/login",
                json={"username": "patient-demo", "password": "patient-demo-password"},
            )
            assert signed_in.status_code == 200
            headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
            own_patient = client.get("/api/v1/patients/PAT-9101", headers=headers)
            other_patient = client.get("/api/v1/patients/PAT-9102", headers=headers)
            assert own_patient.status_code == 200
            assert other_patient.status_code == 404
    finally:
        app.dependency_overrides.pop(_repository, None)


def test_profile_update_cors_preflight_allows_put_without_credentials():
    with TestClient(app) as client:
        response = client.options(
            "/api/v1/patients/PAT-9101",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "PUT" in response.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in response.headers
